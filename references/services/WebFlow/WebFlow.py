"""WebFlow browser session: opens the dashboard, creates jobs and fills them from variant dicts."""
import logging
import time
from pathlib import Path
from urllib.parse import urlsplit
from typing import Callable

from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.edge.options import Options
from selenium.webdriver.support import expected_conditions as EC
from selenium.webdriver.support.ui import WebDriverWait

from autohub.core.progress import ProgressCallback, no_progress

from . import Constants as Constants
from .Body import Body
from .browser import edge_service
from .components import wait_until_idle
from .FilesTab import FilesTab
from .InstanceMembers import InstanceMembers
from .job_filler import JobFiller
from .job_batch import JobBatch
from .job_cancel import cancel_open_job
from .operation_log import CANCELLED, FAILED, job_id_from_link, logged_operation
from .SideMenuBar import SideMenuBar
from .step_log import run_step, set_step_observer
from .step_trace import StepTrace
from .xml_export import export_xml

_logger = logging.getLogger(__name__)


def _is_browser_error_page(driver) -> bool:
    return "ERR_UNEXPECTED" in driver.page_source


def _wait_for_loading_screen_to_clear(driver) -> None:
    WebDriverWait(driver, Constants.WEBFLOW_TIMEOUT).until(
        EC.invisibility_of_element_located((By.CLASS_NAME, Constants.WEBFLOW_LOADING_SCREEN_CLASS))
    )


def _job_context(arguments: dict) -> str:
    return f"job {arguments['job_id']}"


def _link_context(arguments: dict) -> str:
    return f"job {job_id_from_link(arguments['link'])}"


def _variants_context(arguments: dict) -> str:
    part_numbers = [str(v.get("part_number", "")) for v in arguments["variants"] if isinstance(v, dict)]
    return f"{len(part_numbers)} variant(s): {', '.join(part_numbers)}"


def _variant_context(arguments: dict) -> str:
    variant = arguments["variant"]
    return f"part {variant.get('part_number', '')}" if isinstance(variant, dict) else ""


def _member_context(arguments: dict) -> str:
    return f"job {arguments['job_id']}, user {arguments['name']}"


def _cancel_outcome(result: bool) -> str:
    return CANCELLED if result else FAILED


class WebFlow(webdriver.Edge):

    @logged_operation(_logger, "Start Edge browser")
    def __init__(
        self,
        driver_path: str = "",
        base_url: str = "https://rb-pde-int.bosch.com:8881/app/dashboard",
        trace_dir: str = "",
    ):
        _logger.info("Starting the Edge browser (driver path: %s, base URL: %s)", driver_path or "auto", base_url)
        self.driver_path = driver_path
        self.base_url = base_url

        super().__init__(service=edge_service(driver_path), options=Options())
        self.maximize_window()
        self.implicitly_wait(Constants.IMPLICIT_WAIT)

        self.side_menu_bar = SideMenuBar(self)
        self.body = Body(self)
        self.job_filler = JobFiller(self.side_menu_bar, self.body)
        self.general_options: dict[str, list[str]] = {}
        _logger.info("Edge browser started")
        if trace_dir:  # record the page after every step
            set_step_observer(StepTrace(self, Path(trace_dir)))

    def quit(self):
        # A second quit would send DELETE /session to a stopped driver and
        # make urllib3 retry against a refused port for several seconds.
        if getattr(self, "_closed", False):
            return
        self._closed = True
        set_step_observer(None)
        super().quit()

    def __exit__(self, exc_type, exc_val, exc_tb):
        _logger.info("Closing the browser")
        self.quit()

    @logged_operation(_logger, "Open WebFlow dashboard (login)")
    def open_dashboard_page(self) -> bool:

        _logger.info("Opening the WebFlow dashboard: %s", self.base_url)
        self.get(self.base_url)

        number_attempts = 0
        while self.title != Constants.WEBFLOW_TITLE and number_attempts < Constants.WEBFLOW_MAX_ATTEMPTS:
            self.refresh()
            time.sleep(Constants.WEBFLOW_REFRESH_INTERVAL)
            number_attempts += 1
            _logger.info("Dashboard not ready (title %r), refreshed (attempt %d/%d)", self.title, number_attempts, Constants.WEBFLOW_MAX_ATTEMPTS)

        if self.title != Constants.WEBFLOW_TITLE:
            _logger.error("The WebFlow dashboard did not open after %d attempts", number_attempts)
            self.quit()
            return False

        _wait_for_loading_screen_to_clear(self)

        wait_until_idle(self)

        _logger.info("The WebFlow dashboard is open")
        return True

    def job_url(self, job_id: str) -> str:
        url = urlsplit(self.base_url)
        return f"{url.scheme}://{url.netloc}/app/ShowJob/{job_id}"

    @logged_operation(_logger, "Open job", _job_context)
    def open_job(self, job_id: str, url: str | None = None) -> bool:
        url = url or self.job_url(job_id)
        _logger.info("Opening job %s: %s", job_id, url)
        try:
            self.get(url)
            for attempt in range(Constants.WEBFLOW_MAX_ATTEMPTS):
                if not _is_browser_error_page(self):
                    break
                _logger.warning(
                    "Edge showed ERR_UNEXPECTED while opening job %s; refreshing (attempt %d/%d)",
                    job_id, attempt + 1, Constants.WEBFLOW_MAX_ATTEMPTS,
                )
                self.refresh()
                time.sleep(Constants.WEBFLOW_REFRESH_INTERVAL)
            if _is_browser_error_page(self):
                _logger.error(
                    "Edge still shows ERR_UNEXPECTED after %d refresh attempts for job %s",
                    Constants.WEBFLOW_MAX_ATTEMPTS, job_id,
                )
                self.quit()
                return False
            WebDriverWait(self, Constants.WEBFLOW_TIMEOUT).until(
                EC.title_is(Constants.WEBFLOW_TITLE)
            )
            _wait_for_loading_screen_to_clear(self)
            if not wait_until_idle(self):
                _logger.error("Job %s is still busy", job_id)
                return False
            WebDriverWait(self, Constants.WEBFLOW_TIMEOUT).until(
                EC.visibility_of_element_located((By.XPATH, Constants.GENERAL_TAB_XPATH))
            )
            return True
        except Exception:
            _logger.exception("Job %s did not finish loading", job_id)
            return False

    @logged_operation(_logger, "Export job XML", _link_context)
    def export_job_xml(self, link: str) -> bytes:
        """Use the same browser, authentication and page-readiness checks as job creation."""
        job_id = urlsplit(link).path.rstrip("/").rsplit("/", 1)[-1]
        if not self.open_job(job_id, url=link):
            raise RuntimeError(f"Could not open WebFlow job {job_id} for Export XML.")
        return export_xml(self)

    @logged_operation(_logger, "Cancel job", _job_context, _cancel_outcome)
    def cancel_job(self, job_id: str, reason: str) -> bool:
        """False when the job cannot be opened or WebFlow does not confirm the cancellation."""
        if not self.open_job(job_id):
            return False
        try:
            cancel_open_job(self, reason)
            return True
        except Exception:
            _logger.exception("Could not cancel WebFlow job %s", job_id)
            return False

    @logged_operation(
        _logger, "Read container CRC32",
        lambda a: f"{_link_context(a)}, file {a['filename']}",
    )
    def get_container_crc32(self, link: str, filename: str) -> str:
        """Reads the Execution Files CRC32, downloading the .cnt only when WebFlow has none."""
        job_id = urlsplit(link).path.rstrip("/").rsplit("/", 1)[-1]
        if not self.open_job(job_id, url=link):
            raise RuntimeError(f"Could not open WebFlow job {job_id} to read {filename} CRC32.")
        files = FilesTab(self)
        if not files.select_files_tab():
            raise RuntimeError(f"Could not open the Files tab for WebFlow job {job_id}.")
        return files.container_crc32(filename)

    @logged_operation(_logger, "Create and fill jobs", _variants_context)
    def create_and_fill_jobs(
        self,
        variants: list,
        tool_version: str,
        routing: str,
        brand: str = "Honda",
        customer_group: str = "JAP",
        working_mode: str = "Honda_PreRun",
        progress: ProgressCallback = no_progress,
        state: dict | None = None,
        checkpoint: Callable[[], None] | None = None,
    ) -> list:
        checkpoint = checkpoint or (lambda: None)
        self.job_filler.checkpoint = checkpoint
        batch = JobBatch(
            self.body.job_creation, self.open_dashboard_page, self.side_menu_bar.click_new_job,
            self.open_job, self._fill_job, self.job_url, self.quit, _logger,
            max_jobs_per_creation=Constants.BODY_JOBCREATION_MAX_JOBS,
        )
        results = batch.run(variants, tool_version, routing, customer_group, working_mode, progress, state, checkpoint)
        self.general_options = self.body.tab.generaltab.general_options
        return results

    @logged_operation(_logger, "Add user to Instance Members", _member_context)
    def add_instance_member(self, job_id: str, name: str) -> bool:
        """Open a saved job and add the user to Instance Members, using the normal flow's steps."""
        if not self.open_job(job_id):
            raise RuntimeError(f"Could not open WebFlow job {job_id}.")
        return InstanceMembers(self).add_user(name)

    @logged_operation(_logger, "Fill job", _variant_context)
    def _fill_job(self, variant: dict) -> list[str]:
        result = self.job_filler.fill(variant)  # runs Save last; Instance Members only follows a saved job
        change_engineer = str((variant.get("ecr") or {}).get("change_engineer") or "").strip()
        if change_engineer and not run_step(
            _logger, "Add Change Engineer to Instance Members",
            InstanceMembers(self).add_user, change_engineer,
        ):
            raise RuntimeError(f"Could not add Change Engineer {change_engineer!r} to Instance Members.")
        return result
