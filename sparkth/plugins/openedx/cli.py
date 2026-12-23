"""Command-line commands of the Open edX plugin.

This module was generated with LLM (Claude) assistance.
"""

import asyncio
import json
from pathlib import Path

import typer
from pydantic import ValidationError

from sparkth.lib.db import session_scope
from sparkth.plugins.openedx.exceptions import InvalidOpenEdxSite
from sparkth.plugins.openedx.models import OpenEdxSite
from sparkth.plugins.openedx.sites import SiteRegistration, create_site, get_site_or_none, update_site

app = typer.Typer()


@app.callback()
def openedx() -> None:
    """Open edX site commands."""


def get_site_registration(path: Path) -> SiteRegistration:
    """Return the site details read from the JSON file at ``path``.

    Raises:
        InvalidOpenEdxSite: the file is not JSON, or its details cannot be used. The message
            names each problem field, never the file's values.
    """
    try:
        return SiteRegistration.model_validate(json.loads(path.read_text()))
    except json.JSONDecodeError as e:
        raise InvalidOpenEdxSite(f"{path} is not valid JSON: {e.msg} (line {e.lineno})") from None
    except ValidationError as e:
        problems = "; ".join(f"{'.'.join(map(str, error['loc']))}: {error['msg']}" for error in e.errors())
        raise InvalidOpenEdxSite(f"{path} cannot be used: {problems}") from None


async def register_site(registration: SiteRegistration) -> tuple[OpenEdxSite, bool]:
    """Save ``registration`` as a site and return it with whether it is new.

    A site that already has the id is replaced detail by detail, so a file is the whole truth
    about its site.
    """
    async with session_scope() as session:
        site = await get_site_or_none(registration.id, session)
        created = site is None
        if site is None:
            site = await create_site(registration, session)
        else:
            site = await update_site(site, registration, session)
        await session.commit()
        return site, created


@app.command("register-site")
def register_site_command(
    path: Path = typer.Argument(..., exists=True, dir_okay=False, readable=True, help="JSON file describing the site"),
) -> None:
    """Register an Open edX site from a JSON file, or update the site that already has its id."""
    try:
        registration = get_site_registration(path)
    except InvalidOpenEdxSite as error:
        typer.secho(str(error), fg=typer.colors.RED)
        raise typer.Exit(code=1) from None

    site, created = asyncio.run(register_site(registration))
    state = "enabled" if site.enabled else "disabled"
    typer.secho(f"{'Registered' if created else 'Updated'} Open edX site '{site.id}' ({state}).", fg=typer.colors.GREEN)
