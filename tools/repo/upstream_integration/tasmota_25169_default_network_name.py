"""Tasmota's setup network went out under the chip's default name (ESP_ and
its MAC) for its first tenth of a second.

Meanwhile the fault suites allow that name as a network of a device that
ran Tasmota."""

PULL = 25169
WHERE = ("tools/repo/fault_verdicts.py",)
THEN = ("Drop the default name's allowance from `fault_verdicts.name_problems`: the fault suites run the "
        "Tasmota this tool installs. Keep the tool's own look for that name (`names.setup_networks`) and the "
        "wait that goes with it in `runner.py`: a device keeps the Tasmota it was converted to. Correct the "
        "\"until then\" paragraph of `docs/device-names.md`.")
