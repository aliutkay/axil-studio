"""Tool registry. Order here is the order on the home page and in the Tools menu (Ctrl+1 …)."""

from axil_studio.tools.debug_bridge import DebugBridgePage
from axil_studio.tools.hdl_generator import HdlGeneratorPage
from axil_studio.tools.ip_library import IPLibraryPage
from axil_studio.tools.regmap import RegMapEditorPage
from axil_studio.tools.system_builder import SystemBuilderPage

TOOLS = [RegMapEditorPage, SystemBuilderPage, HdlGeneratorPage, DebugBridgePage, IPLibraryPage]
TOOLS_BY_ID = {t.tool_id: t for t in TOOLS}
# former tools merged into the System Builder: links to them open it
ALIASES = {"addrmap": "system", "interconnect": "system"}


def resolve(tool_id):
    return ALIASES.get(tool_id, tool_id)
