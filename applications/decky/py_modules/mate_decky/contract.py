"""Translate the subset of the Mate1 wire contract used by the Gaming Mode panel."""
import hashlib
import re

FEATURES = {"configuration.cas", "actions.async", "status.discovery", "events.cec"}
POLICY = ("power_on_boot", "power_on_resume", "standby_on_suspend", "standby_on_shutdown",
          "suspend_on_tv_standby", "wake_host_on_tv_source_request", "remote_input_enabled")


class Incompatible(ValueError):
    def __init__(self, message, product=None):
        super().__init__(message)
        self.product = product


def field(data, key, signature):
    v = data.get(key)
    if v is None or v.signature != signature:
        raise Incompatible("Missing or invalid Mate field: " + key)
    return v.value


def version(data):
    product = field(data, "product_version", "s")
    sha = field(data, "source_sha", "s")
    number = r"(?:0|[1-9][0-9]*)"
    base = rf"{number}\.{number}\.{number}"
    if not re.fullmatch(r"[0-9a-f]{40}", sha):
        raise Incompatible("Invalid Mate source identity.")
    if re.fullmatch(base, product):
        channel = "stable"
    elif re.fullmatch(base + r"-rc\.[1-9][0-9]*", product):
        channel = "candidate"
    elif re.fullmatch(base + r"-dev\+g" + sha, product):
        channel = "development"
    else:
        raise Incompatible("Invalid Mate product version.")
    if field(data, "build_identity", "s") != f"{channel}:{product}:{sha}":
        raise Incompatible("Inconsistent Mate build identity.")
    major = field(data, "api_major", "u")
    minor = field(data, "api_minor", "u")
    if major != 1 or minor < 1 or field(data, "configuration_schema", "u") != 1:
        raise Incompatible("Requires Mate API 1.1 or later in major 1 and configuration schema 1.", product)
    if not FEATURES.issubset(field(data, "features", "as")):
        raise Incompatible("Mate lacks a required API feature.", product)
    return {"product": product, "api": f"{major}.{minor}", "sha": sha}


def config(data):
    if field(data, "schema_version", "u") != 1:
        raise Incompatible("Unsupported configuration schema.")
    result = {k: field(data, k, "b") for k in POLICY}
    result.update(remote_profile=field(data, "remote_profile", "s"),
                  revision=str(field(data, "revision", "t")))
    if result["remote_profile"] != "steamos-parity":
        raise Incompatible("Unsupported remote profile.")
    return result


def capabilities(data):
    return {k: field(data, k, "b") for k in
            ("configuration", "remote_input", "remote_wake", "tv_power_actions", "cec_monitor")}


def status(data):
    if field(data, "schema_version", "u") != 1:
        raise Incompatible("Unsupported status schema.")
    connected = field(data, "injector_connected", "b")
    wake = "Unknown"
    if connected and field(data, "wake_support_known", "b"):
        if not field(data, "wake_supported", "b"):
            wake = "Unsupported"
        elif field(data, "wake_state_known", "b"):
            wake = "Armed" if field(data, "wake_armed", "b") else "Not armed"
    def address(key):
        return field(data, key, "u") if field(data, key + "_available", "b") else None
    identifier = field(data, "device_id", "s") if "device_id" in data else ""
    selected = hashlib.sha256(identifier.encode()).hexdigest()[:8] if identifier else None
    return {"selected": selected,
            "count": str(field(data, "discovered_device_count", "t")) if "discovered_device_count" in data else None,
            "wake_configured": field(data, "wake_configured", "b") if connected and
                data.get("wake_state_known") and field(data, "wake_state_known", "b") and "wake_configured" in data else None,
            "available": field(data, "service_available", "b"), "connected": connected, "session": field(data, "session_state", "s"),
            "device": field(data, "device_name", "s")[:160], "wake": wake,
            "physical": address("physical_address"), "logical": address("logical_address")}


def writable(revision, values):
    from dbus_next import Variant
    if (not isinstance(revision, str) or not re.fullmatch(r"0|[1-9][0-9]{0,19}", revision)
            or int(revision) >= 2**64):
        raise ValueError("Invalid configuration revision.")
    if type(values) is not dict or set(values) != {*POLICY, "remote_profile"}:
        raise ValueError("A complete configuration is required.")
    if any(type(values[k]) is not bool for k in POLICY) or values["remote_profile"] != "steamos-parity":
        raise ValueError("Invalid setting or unsupported remote profile.")
    return int(revision), {k: Variant("b" if k in POLICY else "s", v) for k, v in values.items()}
