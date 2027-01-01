import importlib.util
import inspect
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.append(os.path.join(ROOT, "load_testing"))

"""
*** Check that every flow in all_flows.locustfile.py is a Locust task
"""


def load_all_flows(monkeypatch):
    # The locustfile loads its image fixtures relative to the repository root
    monkeypatch.chdir(ROOT)
    path = os.path.join(ROOT, "load_testing", "all_flows.locustfile.py")
    spec = importlib.util.spec_from_file_location("all_flows_locustfile", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_every_flow_with_a_ratio_runs(monkeypatch):
    all_flows = load_all_flows(monkeypatch)

    tasks = set(all_flows.AllFlows.tasks)
    flows = {
        line.strip().rstrip(")").rsplit("(", 1)[0]
        for task in tasks
        for line in inspect.getsource(task).splitlines()
        if ".do_" in line or ".ial2_sign_" in line
    }

    assert len(tasks) == len([r for r in all_flows.RATIOS.values() if r > 0])
    assert "flow_sign_in.do_sign_in" in flows
    assert "flow_sign_up.do_sign_up" in flows
    assert "flow_ial2_proofing.do_ial2_proofing" in flows
    assert "flow_sp_sign_in.do_sign_in" in flows
    assert "flow_sp_sign_up.do_sign_up" in flows
    assert "flow_sp_ial2_sign_in.ial2_sign_in" in flows
    assert "flow_sp_ial2_sign_up.ial2_sign_up" in flows
