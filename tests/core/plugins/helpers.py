from sqlmodel.ext.asyncio.session import AsyncSession

from sparkth.core.models.plugin import Plugin


async def create_plugin(session: AsyncSession, name: str, enabled: bool = True) -> Plugin:
    """Create and commit a plugin row named ``name``, switched on system-wide unless ``enabled`` is false."""
    plugin = Plugin(name=name, enabled=enabled)
    session.add(plugin)
    await session.commit()
    await session.refresh(plugin)
    return plugin
