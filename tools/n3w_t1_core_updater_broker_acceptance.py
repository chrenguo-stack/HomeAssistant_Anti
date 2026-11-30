from __future__ import annotations

import json
import os
import socket
import ssl
import stat
import struct
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from n3w_t1_core_updater_broker_backup import (
    DEFAULT_BROKER_DATA_DIR,
    DEFAULT_BROKER_OWNER,
    DYNSEC_FILENAME,
    parse_dynsec_summary,
)
from n3w_t1_core_updater_components import adapter_for
from n3w_t1_core_updater_host import EXPECTED_LISTENERS
from n3w_t1_core_updater_v2_common import UpdaterV2Error


DEFAULT_HA_METADATA_FILE = Path("/opt/greenhouse-secrets/mqtt/homeassistant/mqtt-bootstrap.json")
DEFAULT_HA_PASSWORD_FILE = Path("/opt/greenhouse-secrets/mqtt/homeassistant/password")
DEFAULT_MANAGER_ENV_FILE = Path("/opt/greenhouse-secrets/mqtt/manager/runtime.env")
DEFAULT_MANAGER_PASSWORD_FILE = Path("/opt/greenhouse-secrets/mqtt/manager/password")
DEFAULT_BROKER_CA_FILE = Path("/etc/n3wfc4/tls/ca.pem")
DEFAULT_BROKER_TLS_SERVER_NAME = "armbian"
WRONG_SNI_PROBE_HOSTNAME = "wrong-host.invalid"
INVALID_PASSWORD_PROBE_VALUE = "n3w-ota-invalid-probe-credential-must-reject"


@dataclass(frozen=True, slots=True)
class MqttCredentials:
    username: str
    password: str
    client_id: str


@dataclass(frozen=True, slots=True)
class MqttProbeResult:
    connected: bool
    connack_reason_code: int | None = None
    tls_version: str | None = None
    error_code: str | None = None

    def public(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "connack_reason_code": self.connack_reason_code,
            "tls_version": self.tls_version,
            "error_code": self.error_code,
        }


def _varint(value: int) -> bytes:
    if not 0 <= value <= 268435455:
        raise UpdaterV2Error("mqtt_remaining_length_invalid")
    encoded = bytearray()
    while True:
        digit = value % 128
        value //= 128
        if value:
            digit |= 0x80
        encoded.append(digit)
        if not value:
            return bytes(encoded)


def _utf8(value: str) -> bytes:
    payload = value.encode("utf-8")
    if not payload or len(payload) > 65535 or b"\x00" in payload:
        raise UpdaterV2Error("mqtt_utf8_invalid")
    return struct.pack("!H", len(payload)) + payload


def _binary(value: bytes) -> bytes:
    if not value or len(value) > 65535:
        raise UpdaterV2Error("mqtt_binary_invalid")
    return struct.pack("!H", len(value)) + value


def build_mqtt5_connect_packet(
    *,
    client_id: str,
    username: str | None = None,
    password: str | None = None,
    keepalive: int = 10,
) -> bytes:
    flags = 0x02  # Clean Start
    payload = _utf8(client_id)
    if username is not None:
        flags |= 0x80
        payload += _utf8(username)
    if password is not None:
        if username is None:
            raise UpdaterV2Error("mqtt_password_without_username")
        flags |= 0x40
        payload += _binary(password.encode("utf-8"))
    # Protocol Name "MQTT", Level 5, Connect Flags, Keep Alive, Properties Length=0
    variable = b"\x00\x04MQTT\x05" + bytes([flags]) + struct.pack("!H", keepalive) + b"\x00"
    body = variable + payload
    return b"\x10" + _varint(len(body)) + body


def _recv_exact(stream: socket.socket, size: int) -> bytes:
    blocks = bytearray()
    while len(blocks) < size:
        block = stream.recv(size - len(blocks))
        if not block:
            raise EOFError("mqtt_peer_closed")
        blocks.extend(block)
    return bytes(blocks)


def _recv_varint(stream: socket.socket) -> int:
    multiplier = 1
    value = 0
    for _ in range(4):
        digit = _recv_exact(stream, 1)[0]
        value += (digit & 0x7F) * multiplier
        if not digit & 0x80:
            return value
        multiplier *= 128
    raise ValueError("mqtt_remaining_length_invalid")


def mqtt5_connect_probe(
    *,
    host: str,
    port: int,
    client_id: str,
    username: str | None = None,
    password: str | None = None,
    use_tls: bool = False,
    ca_file: Path | None = None,
    server_hostname: str | None = None,
    timeout: float = 5.0,
) -> MqttProbeResult:
    packet = build_mqtt5_connect_packet(
        client_id=client_id,
        username=username,
        password=password,
    )
    tls_version: str | None = None
    try:
        raw_sock = socket.create_connection((host, port), timeout=timeout)
    except OSError:
        return MqttProbeResult(connected=False, error_code="connection_unavailable")

    stream: socket.socket = raw_sock
    try:
        raw_sock.settimeout(timeout)
        if use_tls:
            if ca_file is None or ca_file.is_symlink() or not ca_file.is_file():
                return MqttProbeResult(connected=False, error_code="tls_ca_file_invalid")
            if not server_hostname:
                return MqttProbeResult(connected=False, error_code="tls_server_hostname_missing")
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
            context.minimum_version = ssl.TLSVersion.TLSv1_2
            context.verify_mode = ssl.CERT_REQUIRED
            context.check_hostname = True
            context.load_verify_locations(cafile=str(ca_file))
            try:
                tls_sock = context.wrap_socket(raw_sock, server_hostname=server_hostname)
            except ssl.SSLCertVerificationError:
                return MqttProbeResult(connected=False, error_code="tls_cert_verification_failed")
            except ssl.SSLError:
                return MqttProbeResult(connected=False, error_code="tls_handshake_failed")
            stream = tls_sock
            tls_version = tls_sock.version()

        stream.sendall(packet)
        packet_type = _recv_exact(stream, 1)[0]
        if packet_type != 0x20:
            return MqttProbeResult(
                connected=False,
                tls_version=tls_version,
                error_code="mqtt_connack_type_invalid",
            )
        remaining = _recv_varint(stream)
        body = _recv_exact(stream, remaining)
        if len(body) < 2:
            return MqttProbeResult(
                connected=False,
                tls_version=tls_version,
                error_code="mqtt_connack_invalid",
            )
        reason_code = int(body[1])
        if reason_code == 0:
            try:
                stream.sendall(b"\xe0\x00")
            except OSError:
                pass
            return MqttProbeResult(
                connected=True,
                connack_reason_code=0,
                tls_version=tls_version,
            )
        return MqttProbeResult(
            connected=False,
            connack_reason_code=reason_code,
            tls_version=tls_version,
            error_code=f"mqtt_connack_rejected:{reason_code}",
        )
    except EOFError:
        return MqttProbeResult(
            connected=False,
            tls_version=tls_version,
            error_code="mqtt_peer_closed",
        )
    except (OSError, ValueError):
        return MqttProbeResult(
            connected=False,
            tls_version=tls_version,
            error_code="mqtt_io_error",
        )
    finally:
        try:
            stream.close()
        except OSError:
            pass


def _read_private_secret(path: Path, *, enforce_mode_600: bool = True) -> str:
    if path.is_symlink() or not path.is_file():
        raise UpdaterV2Error("mqtt_password_file_invalid")
    info = path.stat()
    if enforce_mode_600 and stat.S_IMODE(info.st_mode) != 0o600:
        raise UpdaterV2Error("mqtt_password_file_mode_invalid")
    value = path.read_text(encoding="utf-8").rstrip("\r\n")
    if not value:
        raise UpdaterV2Error("mqtt_password_file_empty")
    return value


def load_ha_mqtt_credentials(
    metadata_file: Path = DEFAULT_HA_METADATA_FILE,
    password_file: Path = DEFAULT_HA_PASSWORD_FILE,
    *,
    enforce_mode_600: bool = True,
) -> MqttCredentials:
    if metadata_file.is_symlink() or not metadata_file.is_file():
        raise UpdaterV2Error("ha_mqtt_metadata_invalid")
    doc = json.loads(metadata_file.read_text(encoding="utf-8"))
    if not isinstance(doc, dict):
        raise UpdaterV2Error("ha_mqtt_metadata_invalid")
    username = doc.get("username")
    if not isinstance(username, str) or not username:
        raise UpdaterV2Error("ha_mqtt_username_invalid")
    client_id = doc.get("client_id")
    if not isinstance(client_id, str) or not client_id.strip():
        client_id = "n3w-ota-broker-probe-ha"
    password = _read_private_secret(password_file, enforce_mode_600=enforce_mode_600)
    return MqttCredentials(
        username=username,
        password=password,
        client_id=client_id.strip(),
    )


def load_manager_mqtt_credentials(
    runtime_env_file: Path = DEFAULT_MANAGER_ENV_FILE,
    password_file: Path = DEFAULT_MANAGER_PASSWORD_FILE,
    *,
    enforce_mode_600: bool = True,
) -> MqttCredentials:
    if runtime_env_file.is_symlink() or not runtime_env_file.is_file():
        raise UpdaterV2Error("manager_mqtt_env_invalid")
    values: dict[str, str] = {}
    for line in runtime_env_file.read_text(encoding="utf-8").splitlines():
        if "=" not in line:
            continue
        key, val = line.split("=", 1)
        if key in {"GH_MQTT_USERNAME", "GH_MQTT_CLIENT_ID"}:
            values[key] = val.strip().strip("'\"")
    username = values.get("GH_MQTT_USERNAME")
    if not username:
        raise UpdaterV2Error("manager_mqtt_username_invalid")
    client_id = values.get("GH_MQTT_CLIENT_ID") or "n3w-ota-broker-probe-manager"
    password = _read_private_secret(password_file, enforce_mode_600=enforce_mode_600)
    return MqttCredentials(
        username=username,
        password=password,
        client_id=client_id,
    )


def is_loopback_only_endpoints(endpoints: Sequence[str], port: int) -> bool:
    if not endpoints:
        return False
    allowed = {f"127.0.0.1:{port}", f"[::1]:{port}", f"::1:{port}"}
    return all(ep in allowed for ep in endpoints)


def evaluate_broker_acceptance(
    *,
    snapshot: dict[str, Any],
    expected_image_ref: str,
    expected_image_id: str,
    expected_runtime_contract_sha256: str,
    expected_peer_runtime: dict[str, Any],
    expected_docker_volumes: Sequence[str],
    observed_docker_volumes: Sequence[str],
    broker_residue_containers: Sequence[dict[str, Any]],
    port_1883_endpoints: Sequence[str],
    ingress_guard_active: bool,
    expected_dynsec_summary: dict[str, Any],
    broker_data_dir: Path = DEFAULT_BROKER_DATA_DIR,
    expected_owner: tuple[int, int] | None = DEFAULT_BROKER_OWNER,
    ha_credentials: MqttCredentials,
    manager_credentials: MqttCredentials,
    ca_file: Path = DEFAULT_BROKER_CA_FILE,
    tls_server_name: str = DEFAULT_BROKER_TLS_SERVER_NAME,
    plaintext_host: str = "127.0.0.1",
    plaintext_port: int = 1883,
    tls_host: str = "127.0.0.1",
    tls_port: int = 8883,
    probe_timeout: float = 5.0,
) -> dict[str, Any]:
    """Run all V1.3 Section 6 positive & negative Broker acceptance checks."""
    checks: dict[str, dict[str, Any]] = {}

    # 1. Container & runtime identity
    runtime = snapshot.get("runtime") if isinstance(snapshot, dict) else None
    broker_rt = runtime.get("broker") if isinstance(runtime, dict) else None
    id_ok = (
        isinstance(broker_rt, dict)
        and broker_rt.get("image_ref") == expected_image_ref
        and broker_rt.get("image_id") == expected_image_id
        and broker_rt.get("runtime_contract_sha256") == expected_runtime_contract_sha256
        and len(broker_residue_containers) == 0
    )
    checks["container_identity"] = {
        "pass": id_ok,
        "observed_image_ref": broker_rt.get("image_ref") if isinstance(broker_rt, dict) else None,
        "residue_count": len(broker_residue_containers),
    }

    # 2. Docker volume invariant (KF-103 guard: zero anonymous /mosquitto/log leak)
    exp_vols = sorted(expected_docker_volumes)
    obs_vols = sorted(observed_docker_volumes)
    extra_vols = sorted(set(obs_vols) - set(exp_vols))
    missing_vols = sorted(set(exp_vols) - set(obs_vols))
    checks["docker_volume_invariant"] = {
        "pass": exp_vols == obs_vols,
        "extra_volumes": extra_vols,
        "missing_volumes": missing_vols,
    }

    # 3. Listener & ingress guard contract
    listeners = snapshot.get("listeners")
    loopback_1883 = is_loopback_only_endpoints(port_1883_endpoints, plaintext_port)
    checks["listener_and_ingress_guard"] = {
        "pass": (
            listeners == EXPECTED_LISTENERS
            and loopback_1883
            and ingress_guard_active is True
        ),
        "listeners_match": listeners == EXPECTED_LISTENERS,
        "loopback_1883_only": loopback_1883,
        "ingress_guard_active": ingress_guard_active,
    }

    # 4. Live TLS 1.2+ handshake + SNI + Manager authenticated MQTT 5.0
    tls_auth = mqtt5_connect_probe(
        host=tls_host,
        port=tls_port,
        client_id=manager_credentials.client_id,
        username=manager_credentials.username,
        password=manager_credentials.password,
        use_tls=True,
        ca_file=ca_file,
        server_hostname=tls_server_name,
        timeout=probe_timeout,
    )
    wrong_sni = mqtt5_connect_probe(
        host=tls_host,
        port=tls_port,
        client_id="n3w-ota-broker-probe-wrong-sni",
        username=manager_credentials.username,
        password=manager_credentials.password,
        use_tls=True,
        ca_file=ca_file,
        server_hostname=WRONG_SNI_PROBE_HOSTNAME,
        timeout=probe_timeout,
    )
    tls_ok = (
        tls_auth.connected is True
        and tls_auth.tls_version in {"TLSv1.2", "TLSv1.3"}
        and wrong_sni.connected is False
        and wrong_sni.error_code == "tls_cert_verification_failed"
    )
    checks["tls_8883_authenticated_and_sni"] = {
        "pass": tls_ok,
        "authenticated_tls": tls_auth.public(),
        "wrong_sni_rejected": wrong_sni.public(),
    }

    # 5. Authenticated loopback 1883 HA probe
    ha_auth = mqtt5_connect_probe(
        host=plaintext_host,
        port=plaintext_port,
        client_id=ha_credentials.client_id,
        username=ha_credentials.username,
        password=ha_credentials.password,
        use_tls=False,
        timeout=probe_timeout,
    )
    checks["plaintext_1883_authenticated"] = {
        "pass": ha_auth.connected is True,
        "probe": ha_auth.public(),
    }

    # 6. Negative access boundary proofs (V1.3 Section 6 mandatory!)
    anon_1883 = mqtt5_connect_probe(
        host=plaintext_host,
        port=plaintext_port,
        client_id="n3w-ota-broker-probe-anon-1883",
        use_tls=False,
        timeout=probe_timeout,
    )
    anon_8883 = mqtt5_connect_probe(
        host=tls_host,
        port=tls_port,
        client_id="n3w-ota-broker-probe-anon-8883",
        use_tls=True,
        ca_file=ca_file,
        server_hostname=tls_server_name,
        timeout=probe_timeout,
    )
    bad_pw_1883 = mqtt5_connect_probe(
        host=plaintext_host,
        port=plaintext_port,
        client_id="n3w-ota-broker-probe-bad-pw",
        username=ha_credentials.username,
        password=INVALID_PASSWORD_PROBE_VALUE,
        use_tls=False,
        timeout=probe_timeout,
    )
    def _is_explicit_mqtt_rejection(
        probe: MqttProbeResult, *, require_tls: bool = False
    ) -> bool:
        if probe.connected is not False:
            return False
        if require_tls and not probe.tls_version:
            return False
        code = probe.error_code or ""
        if (
            probe.connack_reason_code is not None
            and probe.connack_reason_code != 0
            and code == f"mqtt_connack_rejected:{probe.connack_reason_code}"
        ):
            return True
        return code == "mqtt_peer_closed"

    neg_ok = (
        _is_explicit_mqtt_rejection(anon_1883, require_tls=False)
        and _is_explicit_mqtt_rejection(anon_8883, require_tls=True)
        and _is_explicit_mqtt_rejection(bad_pw_1883, require_tls=False)
    )
    checks["negative_anonymous_and_bad_auth"] = {
        "pass": neg_ok,
        "anonymous_1883": anon_1883.public(),
        "anonymous_8883": anon_8883.public(),
        "invalid_auth_1883": bad_pw_1883.public(),
    }

    # 7. Dynamic Security semantic continuity
    dynsec_path = broker_data_dir / DYNSEC_FILENAME
    dynsec_error: str | None = None
    dynsec_ok = False
    observed_summary: dict[str, Any] | None = None
    try:
        info = dynsec_path.stat()
        mode_ok = stat.S_IMODE(info.st_mode) == 0o600
        owner_ok = (
            expected_owner is None
            or (info.st_uid, info.st_gid) == expected_owner
        )
        observed_summary = parse_dynsec_summary(dynsec_path)
        dynsec_ok = (
            mode_ok
            and owner_ok
            and observed_summary == expected_dynsec_summary
        )
        if not mode_ok:
            dynsec_error = "dynsec_mode_invalid"
        elif not owner_ok:
            dynsec_error = "dynsec_owner_invalid"
        elif observed_summary != expected_dynsec_summary:
            dynsec_error = "dynsec_semantic_drift"
    except (OSError, UpdaterV2Error) as error:
        dynsec_error = str(error)
    checks["dynsec_semantic_continuity"] = {
        "pass": dynsec_ok,
        "error": dynsec_error,
        "observed_semantic_sha256": (
            observed_summary.get("semantic_sha256")
            if isinstance(observed_summary, dict)
            else None
        ),
    }

    # 8. Application & peer runtime continuity
    peer_ok = False
    peer_error: str | None = None
    try:
        adapter_for("broker").verify_peer_runtime(snapshot, expected_peer_runtime)
        peer_ok = True
    except Exception as error:
        peer_error = str(error)
    ha_http = snapshot.get("homeassistant_http_status")
    ha_http_ok = ha_http in {200, 401}
    checks["application_and_peer_continuity"] = {
        "pass": peer_ok and ha_http_ok,
        "peer_runtime_ok": peer_ok,
        "peer_error": peer_error,
        "homeassistant_http_status": ha_http,
    }

    failed = sorted(name for name, result in checks.items() if not result["pass"])
    return {
        "verdict": "PASS" if not failed else "FAIL",
        "failed_checks": failed,
        "checks": checks,
    }
