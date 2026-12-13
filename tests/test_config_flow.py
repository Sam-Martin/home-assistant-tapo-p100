from collections.abc import Mapping
from unittest.mock import AsyncMock, patch

from homeassistant import config_entries
from homeassistant.const import CONF_PASSWORD, CONF_SCAN_INTERVAL, CONF_USERNAME
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.service_info.dhcp import DhcpServiceInfo
from homeassistant.helpers.translation import async_get_translations
from plugp100.discovery import DiscoveredDevice
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
import voluptuous as vol

from custom_components.tapo import (
    CONF_DISCOVERED_DEVICE_INFO,
    CONF_HOST,
    CONF_MAC,
    DEFAULT_POLLING_RATE_S,
    DOMAIN,
)
from custom_components.tapo.config_flow import (
    STEP_ADVANCED_CONFIGURATION,
    STEP_AUTH_DATA_SCHEMA,
    STEP_USER_DATA_SCHEMA,
    step_options,
)
from custom_components.tapo.const import STEP_DISCOVERY_REQUIRE_AUTH

from .conftest import IP_ADDRESS, MAC_ADDRESS


async def test_discovery_auth(
    hass: HomeAssistant, mock_discovery: DiscoveredDevice
) -> None:
    """Test step required authentication on discovery."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN,
        context={
            "source": config_entries.SOURCE_INTEGRATION_DISCOVERY,
        },
        data={
            CONF_HOST: IP_ADDRESS,
            CONF_MAC: MAC_ADDRESS,
            CONF_SCAN_INTERVAL: DEFAULT_POLLING_RATE_S,
            CONF_DISCOVERED_DEVICE_INFO: mock_discovery.as_dict,
        },
    )
    await hass.async_block_till_done()
    assert result["type"] == "form"
    assert result["step_id"] == STEP_DISCOVERY_REQUIRE_AUTH

    auth_result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        user_input={
            CONF_USERNAME: "fake_username",
            CONF_PASSWORD: "fake_password",
        },
    )

    assert auth_result["type"] is FlowResultType.CREATE_ENTRY
    assert auth_result["context"]["unique_id"] == MAC_ADDRESS
    assert auth_result["data"][CONF_USERNAME] == "fake_username"
    assert auth_result["data"][CONF_PASSWORD] == "fake_password"
    assert auth_result["data"][CONF_HOST] == mock_discovery.ip
    assert auth_result["data"][CONF_SCAN_INTERVAL] == 30
    assert auth_result["data"][CONF_DISCOVERED_DEVICE_INFO] == mock_discovery.as_dict


async def test_discovery_ip_change_dhcp(
    hass: HomeAssistant, mock_discovery: DiscoveredDevice
) -> None:
    mock_config_entry = MockConfigEntry(
        domain=DOMAIN,
        data={
            CONF_HOST: mock_discovery.ip,
            CONF_USERNAME: "mock",
            CONF_PASSWORD: "mock",
            CONF_SCAN_INTERVAL: 5000,
        },
        version=8,
        unique_id=dr.format_mac(mock_discovery.mac),
    )
    with patch(
        "plugp100.api.tapo_client.TapoClient.get_device_info",
        AsyncMock(side_effect=Exception("Something wrong")),
    ):
        mock_config_entry.add_to_hass(hass)
        await hass.config_entries.async_setup(mock_config_entry.entry_id)
        await hass.async_block_till_done()

    assert mock_config_entry.state == config_entries.ConfigEntryState.SETUP_RETRY

    with patch(
        "custom_components.tapo.config_flow.discover_tapo_device",
        AsyncMock(return_value=mock_discovery),
    ):
        discovery_result = await hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": config_entries.SOURCE_DHCP},
            data=DhcpServiceInfo(
                ip="127.0.0.2",
                macaddress=MAC_ADDRESS.replace(":", ""),
                hostname="hostname",
            ),
        )
        assert discovery_result["type"] is FlowResultType.ABORT
        assert discovery_result["reason"] == "already_configured"
        assert mock_config_entry.data[CONF_HOST] == "127.0.0.2"


@pytest.mark.parametrize(
    "schema",
    [
        pytest.param(STEP_USER_DATA_SCHEMA, id="user"),
        pytest.param(STEP_AUTH_DATA_SCHEMA, id="discovery_auth_confirm"),
        pytest.param(STEP_ADVANCED_CONFIGURATION, id="advanced_config"),
        pytest.param(
            step_options(MockConfigEntry(domain=DOMAIN, data={CONF_HOST: IP_ADDRESS})),
            id="options_init",
        ),
    ],
)
def test_schema_marker_descriptions_are_mappings(schema: vol.Schema) -> None:
    """Field descriptions belong in translations; markers only carry mappings."""
    assert all(
        key.description is None or isinstance(key.description, Mapping)
        for key in schema.schema
        if isinstance(key, vol.Marker)
    )


HOST_DESCRIPTION = "The IP address of your tapo device (must be static)"
USERNAME_DESCRIPTION = "The username used with Tapo App, so your email"
PASSWORD_DESCRIPTION = "The password used with Tapo App"
SCAN_INTERVAL_DESCRIPTION = "Polling rate in seconds (e.g. 0.5 seconds means 500ms)"


@pytest.mark.parametrize(
    ("category", "step_id", "schema", "expected"),
    [
        pytest.param(
            "config",
            "user",
            STEP_USER_DATA_SCHEMA,
            {
                CONF_HOST: HOST_DESCRIPTION,
                CONF_USERNAME: USERNAME_DESCRIPTION,
                CONF_PASSWORD: PASSWORD_DESCRIPTION,
            },
            id="user",
        ),
        pytest.param(
            "config",
            "discovery_auth_confirm",
            STEP_AUTH_DATA_SCHEMA,
            {
                CONF_USERNAME: USERNAME_DESCRIPTION,
                CONF_PASSWORD: PASSWORD_DESCRIPTION,
            },
            id="discovery_auth_confirm",
        ),
        pytest.param(
            "config",
            "advanced_config",
            STEP_ADVANCED_CONFIGURATION,
            {CONF_SCAN_INTERVAL: SCAN_INTERVAL_DESCRIPTION},
            id="advanced_config",
        ),
        pytest.param(
            "options",
            "init",
            step_options(MockConfigEntry(domain=DOMAIN, data={CONF_HOST: IP_ADDRESS})),
            {
                CONF_HOST: HOST_DESCRIPTION,
                CONF_SCAN_INTERVAL: SCAN_INTERVAL_DESCRIPTION,
            },
            id="options_init",
        ),
    ],
)
async def test_schema_fields_have_translated_descriptions(
    hass: HomeAssistant,
    category: str,
    step_id: str,
    schema: vol.Schema,
    expected: dict[str, str],
) -> None:
    """Every form field shows its help text from translations."""
    translations = await async_get_translations(hass, "en", category, [DOMAIN])
    prefix = f"component.{DOMAIN}.{category}.step.{step_id}.data_description"

    assert {str(key) for key in schema.schema} == set(expected)
    assert {
        field: translations.get(f"{prefix}.{field}") for field in expected
    } == expected
