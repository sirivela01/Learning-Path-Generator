from langchain_core.messages import HumanMessage
from langchain_core.runnables import RunnableConfig
from prompt import user_goal_prompt
from langgraph.prebuilt import create_react_agent
from langchain_mcp_adapters.client import MultiServerMCPClient
from langchain_google_genai import ChatGoogleGenerativeAI
from composio import Composio
from composio_langchain import LangchainProvider
from typing import Optional, Any, Callable
import asyncio

cfg = RunnableConfig(recursion_limit=100)


def initialize_model(google_api_key: str) -> ChatGoogleGenerativeAI:
    return ChatGoogleGenerativeAI(
        model="gemini-3.5-flash-lite",
        google_api_key=google_api_key
    )


def _normalize_composio_api_key(api_key: str) -> str:
    """Strip an accidental `COMPOSIO_API_KEY=` prefix and surrounding whitespace."""
    cleaned = api_key.strip()
    if cleaned.startswith("COMPOSIO_API_KEY="):
        cleaned = cleaned.split("=", 1)[1].strip()
    return cleaned


def _resolve_composio_user_id(composio: Composio, toolkits: list[str]) -> str:
    """Find the user_id owning an active connected account for the requested toolkits."""
    try:
        accounts = composio.connected_accounts.list(toolkit_slugs=toolkits, statuses=["ACTIVE"])
        items = getattr(accounts, "items", None) or []
        for item in items:
            uid = getattr(item, "user_id", None)
            if uid:
                return uid
    except Exception:
        pass
    return "default"


def _load_composio_tools(
    composio_api_key: str,
    secondary_tool: str,
    composio_user_id: Optional[str] = None,
    progress_callback: Optional[Callable[[str], None]] = None,
) -> list[Any]:
    """Load YouTube and Drive/Notion tools from Composio using LangchainProvider."""
    clean_key = _normalize_composio_api_key(composio_api_key)
    composio = Composio(api_key=clean_key, provider=LangchainProvider())

    secondary_slug = "googledrive" if secondary_tool == "Drive" else "notion"
    toolkits = ["youtube", secondary_slug]

    if progress_callback:
        progress_callback(
            f"Added {'Google Drive' if secondary_tool == 'Drive' else 'Notion'} integration... ✅"
        )
        progress_callback("Getting available tools from Composio... ✅")

    user_id = (composio_user_id or "").strip() or _resolve_composio_user_id(composio, toolkits)
    tools = composio.tools.get(user_id=user_id, toolkits=toolkits, limit=50)
    if not tools:
        raise ValueError(
            "No Composio tools were returned. Make sure YouTube and "
            f"{'Google Drive' if secondary_tool == 'Drive' else 'Notion'} are connected in your Composio workspace."
        )
    return tools


async def setup_agent_with_tools(
    google_api_key: str,
    youtube_pipedream_url: Optional[str] = None,
    drive_pipedream_url: Optional[str] = None,
    notion_pipedream_url: Optional[str] = None,
    composio_api_key: Optional[str] = None,
    secondary_tool: str = "Drive",
    composio_user_id: Optional[str] = None,
    progress_callback: Optional[Callable[[str], None]] = None
) -> Any:
    """
    Set up the agent with YouTube and Drive/Notion tools via Composio API Key or MCP URLs.
    """
    try:
        if progress_callback:
            progress_callback("Setting up agent with tools... ✅")

        if composio_api_key:
            tools = _load_composio_tools(
                composio_api_key=composio_api_key,
                secondary_tool=secondary_tool,
                composio_user_id=composio_user_id,
                progress_callback=progress_callback,
            )
        else:
            # Initialize tools configuration with mandatory YouTube MCP URL
            tools_config = {
                "youtube": {
                    "url": youtube_pipedream_url,
                    "transport": "streamable_http"
                }
            }

            if drive_pipedream_url:
                tools_config["drive"] = {
                    "url": drive_pipedream_url,
                    "transport": "streamable_http"
                }
                if progress_callback:
                    progress_callback("Added Google Drive integration... ✅")

            if notion_pipedream_url:
                tools_config["notion"] = {
                    "url": notion_pipedream_url,
                    "transport": "streamable_http"
                }
                if progress_callback:
                    progress_callback("Added Notion integration... ✅")

            if progress_callback:
                progress_callback("Initializing MCP client... ✅")
            mcp_client = MultiServerMCPClient(tools_config)

            if progress_callback:
                progress_callback("Getting available tools... ✅")
            tools = await mcp_client.get_tools()

        if progress_callback:
            progress_callback("Creating AI agent... ✅")
        mcp_orch_model = initialize_model(google_api_key)
        agent = create_react_agent(mcp_orch_model, tools)

        if progress_callback:
            progress_callback("Setup complete! Starting to generate learning path... ✅")

        return agent
    except Exception as e:
        print(f"Error in setup_agent_with_tools: {str(e)}")
        raise


def run_agent_sync(
    google_api_key: str,
    youtube_pipedream_url: Optional[str] = None,
    drive_pipedream_url: Optional[str] = None,
    notion_pipedream_url: Optional[str] = None,
    composio_api_key: Optional[str] = None,
    secondary_tool: str = "Drive",
    composio_user_id: Optional[str] = None,
    user_goal: str = "",
    progress_callback: Optional[Callable[[str], None]] = None
) -> dict:
    """
    Synchronous wrapper for running the agent.
    """
    async def _run():
        try:
            agent = await setup_agent_with_tools(
                google_api_key=google_api_key,
                youtube_pipedream_url=youtube_pipedream_url,
                drive_pipedream_url=drive_pipedream_url,
                notion_pipedream_url=notion_pipedream_url,
                composio_api_key=composio_api_key,
                secondary_tool=secondary_tool,
                composio_user_id=composio_user_id,
                progress_callback=progress_callback
            )

            learning_path_prompt = "User Goal: " + user_goal + "\n" + user_goal_prompt

            if progress_callback:
                progress_callback("Generating your learning path...")

            result = await agent.ainvoke(
                {"messages": [HumanMessage(content=learning_path_prompt)]},
                config=cfg
            )

            if progress_callback:
                progress_callback("Learning path generation complete!")

            return result
        except Exception as e:
            print(f"Error in _run: {str(e)}")
            raise

    loop = asyncio.new_event_loop()
    asyncio.set_event_loop(loop)
    try:
        return loop.run_until_complete(_run())
    finally:
        loop.close()
