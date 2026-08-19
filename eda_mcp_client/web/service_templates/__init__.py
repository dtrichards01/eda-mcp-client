"""Service templates for EDA VirtualNetwork and related CRs."""
from eda_mcp_client.web.service_templates.virtualnetwork_template import (
    VNET_PROFILES,
    VNET_PROFILE_L2_IRB,
    VNET_PROFILE_L2_ONLY,
    VNET_PROFILE_L3_ROUTED_ONLY,
    VirtualNetworkTemplateInput,
    apply_vnet_profile,
    build_virtualnetwork_cr,
    list_vnet_profiles,
    parse_vnet_template_args,
    template_input_from_args,
    template_schema,
    validate_vnet_template,
)

__all__ = [
    "VNET_PROFILES",
    "VNET_PROFILE_L2_IRB",
    "VNET_PROFILE_L2_ONLY",
    "VNET_PROFILE_L3_ROUTED_ONLY",
    "VirtualNetworkTemplateInput",
    "apply_vnet_profile",
    "build_virtualnetwork_cr",
    "list_vnet_profiles",
    "parse_vnet_template_args",
    "template_input_from_args",
    "template_schema",
    "validate_vnet_template",
]
