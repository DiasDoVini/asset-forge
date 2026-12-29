"""Licenses of third-party assets and what they ask for. Informative, not legal advice: the text at `url` is what counts."""
from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

CC = "https://creativecommons.org"


@dataclass(frozen=True)
class License:
    id: str
    name: str
    url: str = ""
    commercial: bool | None = True      # None = not known
    attribution: bool = False
    share_alike: bool = False
    note: str = ""

    @property
    def use(self) -> str:
        """open: nothing to do; credit: credit the author; restricted: read the conditions; noncommercial; unknown."""
        if self.commercial is None:
            return "unknown"
        if not self.commercial:
            return "noncommercial"
        if self.share_alike or self.note:
            return "restricted"
        return "credit" if self.attribution else "open"

    def describe(self) -> dict[str, Any]:
        return {**asdict(self), "use": self.use}


_SA = "Changed versions of the asset have to be shared under the same license."
LICENSES: dict[str, License] = {x.id: x for x in [
    License("cc0", "CC0 1.0", f"{CC}/publicdomain/zero/1.0/"),
    License("public-domain", "Public domain"),
    License("cc-by-4.0", "CC BY 4.0", f"{CC}/licenses/by/4.0/", attribution=True),
    License("cc-by-3.0", "CC BY 3.0", f"{CC}/licenses/by/3.0/", attribution=True),
    License("cc-by-sa-4.0", "CC BY-SA 4.0", f"{CC}/licenses/by-sa/4.0/", attribution=True, share_alike=True, note=_SA),
    License("cc-by-sa-3.0", "CC BY-SA 3.0", f"{CC}/licenses/by-sa/3.0/", attribution=True, share_alike=True, note=_SA),
    License("oga-by-3.0", "OGA-BY 3.0", "https://opengameart.org/content/oga-by-30-faq", attribution=True),
    License("cc-by-nc-4.0", "CC BY-NC 4.0", f"{CC}/licenses/by-nc/4.0/", commercial=False, attribution=True),
    License("cc-by-nc-sa-4.0", "CC BY-NC-SA 4.0", f"{CC}/licenses/by-nc-sa/4.0/", commercial=False, attribution=True,
            share_alike=True, note=_SA),
    License("mit", "MIT", "https://opensource.org/license/mit", attribution=True),
    License("qal", "Quaternius Asset License", "https://quaternius.com/faq.html",
            note="Free for commercial games, no credit needed; the assets themselves cannot be resold."),
    License("sonniss-gdc", "Sonniss GDC Bundle License", "https://sonniss.com/gdc-bundle-license",
            note="Free inside a finished game, no credit needed; the sounds cannot be redistributed on their own nor used "
                 "to train AI."),
    License("fab-standard", "Fab Standard License", "https://www.fab.com/eula",
            note="Allowed inside your game; the asset cannot be redistributed on its own. Check the listing."),
    License("custom", "Other license", note="Read the conditions of the author before publishing the game."),
    License("own", "Your own work"),
    License("unknown", "Unknown license", commercial=None),
]}


def get(license_id: str | None) -> License:
    return LICENSES.get(license_id or "unknown") or LICENSES["unknown"]


def from_text(text: str) -> str:
    """The license a LICENSE/README file talks about; "" when nothing is recognised."""
    t = " ".join(text.lower().split())
    if "sonniss" in t:
        return "sonniss-gdc"
    if "quaternius asset license" in t or "qal license" in t:
        return "qal"
    for word, lid in (("by-nc-sa", "cc-by-nc-sa-4.0"), ("noncommercial-sharealike", "cc-by-nc-sa-4.0"),
                      ("by-nc", "cc-by-nc-4.0"), ("noncommercial", "cc-by-nc-4.0"), ("non-commercial", "cc-by-nc-4.0"),
                      ("by-sa/3", "cc-by-sa-3.0"), ("by-sa 3", "cc-by-sa-3.0"), ("by-sa", "cc-by-sa-4.0"),
                      ("attribution-sharealike", "cc-by-sa-4.0"), ("oga-by", "oga-by-3.0"),
                      ("licenses/by/3", "cc-by-3.0"), ("cc-by 3", "cc-by-3.0"), ("cc by 3", "cc-by-3.0"),
                      ("licenses/by/", "cc-by-4.0"), ("cc-by", "cc-by-4.0"), ("cc by", "cc-by-4.0"),
                      ("creative commons attribution", "cc-by-4.0"),
                      ("cc0", "cc0"), ("creative commons zero", "cc0"), ("publicdomain/zero", "cc0"),
                      ("public domain", "public-domain"), ("mit license", "mit")):
        if word in t:
            return lid
    return ""
