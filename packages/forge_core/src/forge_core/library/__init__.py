"""Library of free, ready-made assets: search the sources, preview, add to a project, keep the license of everything.

    model.py       items, variants and files (what every source answers with)
    licenses.py    the licenses and what each one allows
    net.py         the only place that touches the internet: allowed hosts, size limits, hashes, resume, cache
    polyhaven.py, ambientcg.py, kaykit.py    one provider per source with an official way in
    packs.py       sources without one (link + "import the zip you downloaded") and how a pack is recognised
    curated.py     collections that match visually
    ingest.py      downloaded files -> ordinary assets
    service.py     search across sources, details, previews
    register.py    license register of a project and its CREDITS / THIRD_PARTY file
    pipelines.py   the jobs (library.add, library.import_pack, library.apply_material) and the engine exporters
"""
