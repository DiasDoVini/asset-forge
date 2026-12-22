"""Audio importer: WAV, FLAC, OGG, MP3, Opus and AIFF.

Writes the same thing as the audio pipelines: audio.wav (24-bit, primary), waveform.png, spectrogram.png and the
statistics (duration, peak, LUFS) in extra.audio. The original file is kept as the source.
"""
from __future__ import annotations

import shutil

from pydantic import BaseModel, ConfigDict, Field

from forge_core.i18n import tr
from forge_core import ImportContext, Importer, OutputFile

from . import dsp, visuals


class AudioOptions(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: str | None = Field(None, description="sfx | music (default: music if 20 s or longer)")
    normalize_lufs: float | None = Field(None, ge=-40, le=-5, description="normalizes the loudness (e.g. -16)")
    trim_silence: bool = Field(False, description="trims the silence at the start and end")
    mono: bool = Field(False, description="mixes down to mono")
    sample_rate: int | None = Field(None, ge=8000, le=192000, description="Resample")


class AudioImporter(Importer):
    id = "audio.import"
    title = "Audio (WAV, FLAC, OGG, MP3, Opus, AIFF)"
    description = "Decodes, generates the waveform and spectrogram and saves as 24-bit WAV; the original is kept as the source."
    exts = {".wav", ".flac", ".ogg", ".mp3", ".opus", ".aiff", ".aif"}
    kind = "sfx"
    Options = AudioOptions

    def run(self, ctx: ImportContext) -> list[OutputFile]:
        o = AudioOptions.model_validate(ctx.options or {})
        try:
            a = dsp.load(ctx.src)
        except Exception as e:
            raise ValueError(tr("could not decode the audio ({suffix}): {e}", suffix=ctx.src.suffix, e=e)) from e
        if a.frames == 0:
            raise ValueError(tr("the audio is empty"))
        if o.trim_silence:
            a = dsp.trim_silence(a)
        if o.mono:
            a = dsp.to_mono(a)
        if o.sample_rate and a.sr != o.sample_rate:
            a = dsp.resample(a, o.sample_rate)
        if o.normalize_lufs is not None:
            a = dsp.normalize_loudness(a, o.normalize_lufs)
        d = ctx.version_dir
        dsp.save(a, d / "audio.wav", subtype="PCM_24")
        visuals.waveform(a).save(d / "waveform.png")
        visuals.spectrogram(a).save(d / "spectrogram.png")
        keep = d / ("source" + ctx.src.suffix.lower())
        shutil.copyfile(ctx.src, keep)
        ctx.meta["kind"] = o.kind or ("music" if a.duration >= 20 else "sfx")
        ctx.extra().update({"audio": dsp.analyze(a), "variations": 1, "original_format": ctx.src.suffix.lstrip(".").upper()})
        return [OutputFile(d / "audio.wav", "primary", "audio/wav"), OutputFile(d / "waveform.png", "preview"),
                OutputFile(d / "spectrogram.png", "report"), OutputFile(keep, "source")]


IMPORTERS = [AudioImporter()]
