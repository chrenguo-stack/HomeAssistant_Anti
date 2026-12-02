from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from .ha_discovery import _manager_version
from .ingest import PublishMessage
from .t1_ota_manager import (
    PRODUCT_INTENT_ACTIONS,
    PRODUCT_INTENT_COMPONENTS,
    PRODUCT_INTENT_REQUEST_SCHEMA,
    ApprovedManifest,
    OtaStatus,
    ProductIntentPanel,
    ProductOtaSnapshot,
)
from .topics import (
    t1_homeassistant_ota_attributes_topic,
    t1_homeassistant_ota_control_topic,
    t1_homeassistant_ota_state_topic,
)

_CAPACITY_STATUS_MESSAGES = {
    "ha_usb_target_space_insufficient": (
        "USB 剩余空间不足。请释放原 U 盘空间，或插入容量更大的 U 盘后重新点击“准备 Home Assistant 升级”。"
    ),
    "ha_usb_predecessor_space_insufficient": (
        "USB 剩余空间不足，当前镜像备份尚未开始。请释放原 U 盘空间，"
        "或插入容量更大的 U 盘后重新点击“准备 Home Assistant 升级”。"
    ),
    "ha_usb_backup_space_insufficient": (
        "USB 剩余空间不足，系统已恢复原版本。请释放 U 盘空间或更换容量更大的 U 盘后重新准备升级。"
    ),
}


def _status_message(error_code: str | None) -> str | None:
    return _CAPACITY_STATUS_MESSAGES.get(error_code)


def _intent_payload(action: str, release_identity: str) -> str:
    return json.dumps(
        {
            "action": action,
            "target_release_id": release_identity,
        },
        ensure_ascii=False,
        separators=(",", ":"),
        sort_keys=True,
    )


@dataclass(frozen=True, slots=True)
class HomeAssistantUpdateSurface:
    system_id: str
    prefix: str = "homeassistant"

    @property
    def update_discovery_topic(self) -> str:
        return f"{self.prefix}/update/n3w_t1_homeassistant/config"

    @property
    def prepare_discovery_topic(self) -> str:
        return f"{self.prefix}/button/n3w_t1_homeassistant_prepare/config"

    @property
    def product_discovery_topic(self) -> str:
        return f"{self.prefix}/sensor/n3w_t1_system_ota/config"

    def _device_info(self) -> dict[str, Any]:
        return {
            "identifiers": [f"gh_{self.system_id}_t1"],
            "name": "N3-W T1",
            "manufacturer": "Greenhouse Monitoring System",
            "model": "N3-W T1 Edge Host",
        }

    @staticmethod
    def _origin() -> dict[str, str]:
        return {
            "name": "greenhouse-manager",
            "sw_version": _manager_version(),
        }

    def _update_discovery(
        self,
        *,
        manifest: ApprovedManifest | None,
        status: OtaStatus,
    ) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "name": "Home Assistant",
            "unique_id": f"n3w_{self.system_id}_t1_homeassistant_update",
            "device": self._device_info(),
            "origin": self._origin(),
            "state_topic": t1_homeassistant_ota_state_topic(self.system_id),
            "json_attributes_topic": t1_homeassistant_ota_attributes_topic(
                self.system_id
            ),
            "qos": 1,
            "retain": False,
        }
        if manifest is not None and status.ready_to_install:
            payload["command_topic"] = t1_homeassistant_ota_control_topic(
                self.system_id
            )
            payload["payload_install"] = _intent_payload(
                "INSTALL",
                manifest.release_identity,
            )
        return payload

    def _prepare_discovery(
        self,
        *,
        manifest: ApprovedManifest,
    ) -> dict[str, Any]:
        return {
            "name": "准备 Home Assistant 升级",
            "unique_id": f"n3w_{self.system_id}_t1_homeassistant_prepare",
            "device": self._device_info(),
            "origin": self._origin(),
            "entity_category": "config",
            "command_topic": t1_homeassistant_ota_control_topic(self.system_id),
            "payload_press": _intent_payload(
                "PREPARE",
                manifest.release_identity,
            ),
            "qos": 1,
            "retain": False,
        }

    def _product_discovery(self) -> dict[str, Any]:
        topic = t1_homeassistant_ota_attributes_topic(self.system_id)
        return {
            "name": "系统更新状态",
            "unique_id": f"n3w_{self.system_id}_t1_system_ota",
            "device": self._device_info(),
            "origin": self._origin(),
            "state_topic": topic,
            "value_template": (
                "{% set status = value_json.product_ota_status %}"
                "{% set panel = value_json.product_ota_intents | default({}, true) %}"
                "{% set age = as_timestamp(now()) - as_timestamp(panel.observed_at | default(none), 0) %}"
                "{% set message = value_json.product_ota_message | default(none) %}"
                "{% set eject = status and not status.active_component"
                " and panel.usb_eject_state == 'SAFE_TO_REMOVE' and 0 <= age <= 30 %}"
                "{% if not status or not status.transaction_state_available %}状态不可用"
                "{% elif eject %}{{ (message ~ ' · ' if message else '') ~ 'USB 可安全拔除' }}"
                "{% else %}"
                "{{ message or '空闲' }}"
                "{% endif %}"
            ),
            "json_attributes_topic": topic,
            "expire_after": 30,
            "json_attributes_template": (
                "{{ dict(value_json.product_ota_status or {},"
                " product_ota_intents=(value_json.product_ota_intents | default(none))) | tojson }}"
            ),
            "qos": 1,
        }

    @staticmethod
    def _state_payload(status: OtaStatus) -> dict[str, Any]:
        return {
            "installed_version": status.installed_version,
            "latest_version": status.latest_approved_version,
            "title": "Home Assistant",
            "in_progress": status.in_progress,
            "update_percentage": status.progress_percent_or_null,
        }

    @staticmethod
    def _attributes_payload(status: OtaStatus, product_status: ProductOtaSnapshot | None) -> dict[str, Any]:
        return {
            "installed_version": status.installed_version,
            "latest_approved_version": status.latest_approved_version,
            "update_available": status.update_available,
            "ota_phase": status.ota_phase,
            "progress_percent_or_null": status.progress_percent_or_null,
            "ready_to_install": status.ready_to_install,
            "in_progress": status.in_progress,
            "error_code_or_null": status.error_code_or_null,
            "status_message_or_null": _status_message(status.error_code_or_null),
            "product_ota_status": None if product_status is None else {
                **product_status.status,
                "observed_at": product_status.observed_at.isoformat(timespec="seconds"),
            },
        }

    def _product_actions(self, panel: ProductIntentPanel | None) -> list[PublishMessage]:
        messages = []
        for component in PRODUCT_INTENT_COMPONENTS:
            offer = panel["offers"].get(component) if panel else None
            label = {"manager": "Manager", "broker": "Broker"}[component]
            for action in PRODUCT_INTENT_ACTIONS:
                key = f"n3w_t1_{component}_{action.lower()}"
                payload: dict[str, Any] | bytes = b""
                if action == "UPGRADE" and offer is not None and offer["next_action"] == action:
                    payload = {
                        "name": f"升级 {label} {offer['target_tag']}",
                        "unique_id": f"n3w_{self.system_id}_t1_{component}_{action.lower()}",
                        "device": self._device_info(),
                        "origin": self._origin(),
                        "command_topic": t1_homeassistant_ota_control_topic(self.system_id),
                        "payload_press": json.dumps({
                            "schema": PRODUCT_INTENT_REQUEST_SCHEMA,
                            "component": component, "offer_id": offer["offer_id"], "action": action,
                        }, separators=(",", ":")),
                        "qos": 1,
                        "retain": False,
                    }
                messages.append(PublishMessage(f"{self.prefix}/button/{key}/config", payload, 1, True))
        return messages

    @staticmethod
    def _product_message(
        snapshot: ProductOtaSnapshot | None, panel: ProductIntentPanel | None,
    ) -> str | None:
        if snapshot is None or not snapshot.status["transaction_state_available"]:
            return None
        names = {"manager": "Manager", "homeassistant": "Home Assistant", "broker": "Broker"}
        components = snapshot.status["components"]
        active = snapshot.status["active_component"]
        if active is not None:
            status = components[active]["transaction_status"]
            recovering = status in {"ROLLING_BACK", "RECOVERING", "FAILED_EMERGENCY"}
            return f"{names[active]} {'正在恢复' if recovering else '升级进行中'}"

        messages = {
            "QUEUED": "已排队", "RUNNING": "正在处理", "COMMITTED": "升级成功",
            "ROLLED_BACK": "升级失败，已恢复升级前的版本", "REJECTED": "升级未开始",
            "PREPARE_REJECTED": "升级未开始", "NEEDS_RECOVERY": "正在恢复", "OUTCOME_UNKNOWN": "结果待核对",
        }
        results = []
        for component in PRODUCT_INTENT_COMPONENTS:
            offer = panel["offers"].get(component) if panel else None
            status = (offer["last_result"] if offer else None) or components[component]["transaction_status"]
            if status in messages:
                results.append(f"{names[component]} {messages[status]}")
        return " · ".join(results) or None

    def messages(
        self,
        *,
        manifest: ApprovedManifest | None,
        status: OtaStatus,
        product_status: ProductOtaSnapshot | None = None,
        product_intents: ProductIntentPanel | None = None,
    ) -> tuple[PublishMessage, ...]:
        messages: list[PublishMessage] = [
            PublishMessage(
                topic=self.update_discovery_topic,
                payload=self._update_discovery(
                    manifest=manifest,
                    status=status,
                ),
                qos=1,
                retain=True,
            ),
            PublishMessage(
                topic=self.product_discovery_topic,
                payload=self._product_discovery(),
                qos=1,
                retain=True,
            ),
        ]

        prepare_visible = (
            manifest is not None
            and status.update_available
            and not status.ready_to_install
            and not status.in_progress
        )
        if prepare_visible:
            assert manifest is not None
            messages.append(
                PublishMessage(
                    topic=self.prepare_discovery_topic,
                    payload=self._prepare_discovery(manifest=manifest),
                    qos=1,
                    retain=True,
                )
            )
        else:
            messages.append(
                PublishMessage(
                    topic=self.prepare_discovery_topic,
                    payload=b"",
                    qos=1,
                    retain=True,
                )
            )

        messages.extend(self._product_actions(product_intents))
        attributes = self._attributes_payload(status, product_status)
        product_message = self._product_message(product_status, product_intents)
        if product_message is not None:
            attributes["product_ota_message"] = product_message
        if product_intents is not None:
            attributes["product_ota_intents"] = {
                **product_intents, "observed_at": datetime.now(UTC).isoformat(timespec="seconds"),
            }
        messages.extend(
            (
                PublishMessage(
                    topic=t1_homeassistant_ota_state_topic(self.system_id),
                    payload=self._state_payload(status),
                    qos=1,
                    retain=True,
                ),
                PublishMessage(
                    topic=t1_homeassistant_ota_attributes_topic(self.system_id),
                    payload=attributes,
                    qos=1,
                    retain=True,
                ),
            )
        )
        return tuple(messages)
