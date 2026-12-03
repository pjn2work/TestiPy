from __future__ import annotations
from typing import List, TYPE_CHECKING
import os
import json

from time import time
from reportportal_client import create_client, ClientType

from testipy import get_exec_logger
from testipy.configs import enums_data
from testipy.lib_modules.common_methods import dict_without_keys
from testipy.helpers import load_config
from testipy.reporter import ReportInterface

if TYPE_CHECKING:
    from testipy.models import PackageAttr, PackageDetails, SuiteDetails, TestDetails
    from testipy.reporter import ReportManager
from testipy.lib_modules.start_arguments import StartArguments


# to show or not stacktrace
DEBUGCODE = False
SETTINGS_FILE = "reporter_portalio.yaml"

_exec_logger = get_exec_logger()

# TestiPy states -> ReportPortal statuses
RP_STATUS = {
    enums_data.STATE_PASSED: "PASSED",
    enums_data.STATE_FAILED: "FAILED",
    enums_data.STATE_FAILED_KNOWN_BUG: "FAILED",
    enums_data.STATE_SKIPPED: "SKIPPED",
}


def _known_bug_as_passed(state: str) -> str:
    # in ReportPortal a known bug does not fail its parent test or the launch; the use case item still shows it
    return enums_data.STATE_PASSED if state == enums_data.STATE_FAILED_KNOWN_BUG else state


def _test_tags(current_test: TestDetails) -> dict:
    attr = current_test.get_attr()
    tags = {"TAG": " ".join(attr["tags"]), "LEVEL": attr["level"]}
    return {k: v for k, v in tags.items() if v}


def get_credentials(project_name, env_name):
    settings = load_config(SETTINGS_FILE, __file__)
    settings = settings[env_name] if env_name in settings else settings["default"]

    launch_name = project_name if project_name else settings["default_project_name"]

    return settings["url"], settings["rp_proj"], launch_name, settings["token"]


def timestamp():
    return str(int(time() * 1000))


def my_error_handler(exc_info):
    _exec_logger.error(str(exc_info[1]))
    if DEBUGCODE:
        _exec_logger.error(str(exc_info))
        # print(f">> ReportPortalIO Error: {exc_info[1]}")
        # traceback.print_exception(*exc_info)


class ReporterPortalIO(ReportInterface):

    def __init__(self, rm: ReportManager, sa: StartArguments):
        super().__init__(self.__class__.__name__)

        global DEBUGCODE; DEBUGCODE = rm.is_debugcode()

        endpoint, rp_project, launch_name, api_key = get_credentials(rm.get_project_name(), rm.get_environment_name())
        description = dict_without_keys(sa.as_dict(), ("ap", "results_folder_base", "foldername_runtime"))
        description["valid_reporters"] = list(sa.valid_reporters)
        # description.update(param["ap"].get_dict())
        description = json.dumps(description, indent=2, sort_keys=False)

        # start ReportPortal
        self._service = create_client(
            client_type=ClientType.ASYNC,
            endpoint=endpoint,
            project=rp_project,
            api_key=api_key,
            error_handler=my_error_handler
        )

        # launch Tests on ReportPortal
        self._launch_id = self._service.start_launch(
            name=launch_name, start_time=timestamp(), description=str(description)
        )

        self.rm = rm

    def save_file(self, current_test: TestDetails, data, filename: str):
        pass

    def copy_file(self, current_test: TestDetails, orig_filename: str, dest_filename: str, data):
        pass

    def _startup_(self, selected_tests: List[PackageAttr]):
        pass

    def _teardown_(self, end_state: str):
        self._service.finish_launch(end_time=timestamp(), status=RP_STATUS.get(_known_bug_as_passed(end_state), "PASSED"))
        self._service.terminate()

    def start_package(self, pd: PackageDetails):
        pd.reportportal_package_id = self._service.start_test_item(
            name=pd.get_name(), description="Package", start_time=timestamp(), item_type="SUITE")

    def end_package(self, pd: PackageDetails):
        self._service.finish_test_item(end_time=timestamp(), status=None, item_id=pd.reportportal_package_id)

    def start_suite(self, sd: SuiteDetails):
        tags = {
            "TAG": " ".join(sd.suite_attr.tags),
            "LEVEL": sd.suite_attr.level,
        }
        tags = {k: v for k, v in tags.items() if v}
        sd.reportportal_parent_tests = dict()
        sd.reportportal_suite_id = None
        sd.reportportal_suite_id = self._service.start_test_item(
            name=sd.get_name(),
            description="Suite",
            start_time=timestamp(),
            item_type="STORY",
            attributes=tags,
            parent_item_id=sd.package.reportportal_package_id,
        )

    def end_suite(self, sd: SuiteDetails):
        self.__close_parent_tests(sd)
        self._service.finish_test_item(end_time=timestamp(), status=None, item_id=sd.reportportal_suite_id)

    def start_test(self, current_test: TestDetails):
        test_name = current_test.get_name()
        parent_tests = current_test.suite.reportportal_parent_tests
        if test_name in parent_tests:
            parent_tests[test_name]["tests"].append(current_test)
        else:
            if current_test.get_usecase():
                tags = _test_tags(current_test)
                parameters = (
                    current_test.get_attr()["param"]
                    if isinstance(current_test.get_attr()["param"], dict)
                    and len(current_test.get_attr()["param"]) > 0
                    else {"param": str(current_test.get_attr()["param"])}
                )
                start_time = str(int(current_test.get_starttime().timestamp() * 1000))

                parent_item_id = self._service.start_test_item(
                    name=test_name,
                    start_time=start_time,
                    item_type="TEST",
                    description="Test",
                    attributes=tags,
                    parameters=parameters,
                    parent_item_id=current_test.suite.reportportal_suite_id,
                )

                parent_tests[test_name] = {
                    "parent_item_id": parent_item_id,
                    "tests": [current_test],
                    "end_state": enums_data.STATE_PASSED,
                }

    def test_info(self, current_test, info, level, attachment=None, true_html: bool = False):
        pass

    def test_step(
        self,
        current_test,
        state: str,
        reason_of_state: str = "",
        description: str = "",
        take_screenshot: bool = False,
        qty: int = 1,
        exc_value: BaseException = None,
    ):
        pass

    def show_status(self, message: str):
        pass

    def show_alert_message(self, message: str):
        pass

    def input_prompt_message(self, message: str, default_value: str = ""):
        pass

    def end_test(self, current_test, ending_state, end_reason, exc_value: BaseException = None):
        test_name = current_test.get_name(False)

        # Get parent test or suite
        parent_tests = current_test.suite.reportportal_parent_tests
        if test_name in parent_tests:
            parent_item_id = parent_tests[test_name]["parent_item_id"]
            usecase = current_test.get_usecase() or "NO_USECASE"

            severity = enums_data.SEVERITY_STATES_ORDER  # most severe first
            parent_state = _known_bug_as_passed(ending_state)
            if severity.index(parent_state) < severity.index(parent_tests[test_name]["end_state"]):
                parent_tests[test_name]["end_state"] = parent_state
        else:
            parent_item_id = current_test.suite.reportportal_suite_id
            usecase = test_name

        # Create data to send to ReportPortalIO
        tags = _test_tags(current_test)
        parameters = (
            current_test.get_attr()["param"]
            if isinstance(current_test.get_attr()["param"], dict)
            and len(current_test.get_attr()["param"]) > 0
            else {"param": str(current_test.get_attr()["param"])}
        )
        start_time = str(int(current_test.get_starttime().timestamp() * 1000))
        end_time = str(int(current_test.get_endtime().timestamp() * 1000))

        # Start test usecase
        usecase_id = self._service.start_test_item(
            name=usecase,
            start_time=start_time,
            item_type="SCENARIO",
            description=end_reason,
            attributes=tags,
            parameters=parameters,
            parent_item_id=parent_item_id,
        )

        # Log all testInfo and testStep
        self.__log_infos(current_test, usecase_id)
        self.__log_test_steps(current_test, usecase_id)

        # issue_type allowable values: "pb***", "ab***", "si***", "ti***", "nd001". Where *** is locator id
        if ending_state == enums_data.STATE_FAILED_KNOWN_BUG:
            issue = {"issue_type": "pb_1jy24u89zwx81"}
        elif ending_state == enums_data.STATE_FAILED:
            issue = {"issue_type": "pb001"}
        else:
            issue = None

        # Close test usecase
        self._service.finish_test_item(end_time=end_time, status=RP_STATUS.get(ending_state), item_id=usecase_id, issue=issue)

    def __log_infos(self, current_test, item_id):
        for ts, _, level, info, attachment, true_html in current_test.get_info():
            if not true_html:
                if isinstance(attachment, dict):
                    attachment["name"] = os.path.basename(attachment["name"])
                else:
                    attachment = None
                self._service.log(time=str(ts), message=str(info), level=level, attachment=attachment, item_id=item_id)

    def __log_test_steps(self, current_test, item_id):
        tc = current_test.get_test_step_counters()
        if len(tc.get_timed_laps()) > 0:
            self._service.log(time=timestamp(), message=current_test.get_test_step_counters_tabulate(), level="DEBUG", attachment=None, item_id=item_id)
            str_res = "Steps Summary:\n" + tc.summary()
        else:
            str_res = "Test Summary:\n" + current_test.get_counters().summary(verbose=False)
        self._service.log(time=timestamp(), message=str_res, level="INFO", attachment=None, item_id=item_id)

    def __close_parent_tests(self, sd: SuiteDetails):
        # This will close all tests of this suite that have a usecase under them (the usecase items are already closed, now the parent)
        ex = None

        for test_name, parent_test in sd.reportportal_parent_tests.items():
            try:
                end_time = str(
                    int(parent_test["tests"][-1].get_endtime().timestamp() * 1000)
                )
                self._service.finish_test_item(
                    end_time=end_time,
                    status=RP_STATUS.get(parent_test["end_state"]),
                    item_id=parent_test["parent_item_id"],
                )
            except Exception as e:
                ex = e

        if ex:
            raise ex
