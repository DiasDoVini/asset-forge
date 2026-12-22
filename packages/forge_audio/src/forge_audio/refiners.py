"""Audio refiner for advanced generation: the critic sees the waveform + spectrogram and the statistics."""
from __future__ import annotations

from forge_core.i18n import tr
from forge_core.refine import Action, ActionSpec, Brief, Preview, PreviewContext, Refiner, preview_from_image

from . import dsp, visuals


class SoundRefiner(Refiner):
    id = "audio.sound"
    title = "Sound / music"
    description = "SFX, ambience or music refined until it meets the brief (review by waveform, spectrogram and loudness)."
    default_criteria = [
        "Type and character of the sound match the brief (e.g. short, dry impact; continuous ambience)",
        "No excess silence at the start, no abrupt cuts or clicks at the end",
        "No clipping; loudness suited to use in a game",
        "Loops: end → start seam without a visible step in the waveform",
    ]

    def initial_action(self, brief: Brief) -> Action:
        if brief.params.get("music"):
            return Action(pipeline="audio.music", params={"prompt": brief.prompt, **{k: v for k, v in brief.params.items() if k != "music"}},
                          note=tr("first composition from the text"))
        return Action(pipeline="audio.sfx", params={"prompt": brief.prompt, "variations": 2, **brief.params},
                      note=tr("first generation from the text"))

    def actions(self) -> list[ActionSpec]:
        return [
            ActionSpec("audio.sfx", tr("generate the effect again (more specific prompt, another sound_type/duration/seed)"),
                       tr("English prompt, concrete (material, action, distance); suitable sound_type")),
            ActionSpec("audio.music", tr("compose the music again (tags, bpm, key, duration)"), tr("prompt = genre, instruments, mood")),
            ActionSpec("audio.retro", tr("the brief asks for 8/16-bit retro game sound"), tr("preset and seed; sfxr params for fine tuning")),
            ActionSpec("audio.variation", tr("the sound is close, but the timbre/style needs to change"), 'input_asset="$current"; strength 0.3–0.6'),
            ActionSpec("audio.edit", tr("post adjustments: trim, fade, normalize, pitch, filters, reverb, loop"),
                       tr("input_asset=\"$current\"; use the simple fields or ops[]")),
        ]

    def previews(self, ctx: PreviewContext) -> list[Preview]:
        files = ctx.project.store.files_of(ctx.asset, "primary")
        a = dsp.load(files[0])
        st = dsp.analyze(a)
        label = (tr("waveform (top) and spectrogram (bottom) — {duration}s, {lufs} LUFS, peak {peak_db} dBFS, "
                    "{channels} channel(s)", duration=st['duration'], lufs=st['lufs'], peak_db=st['peak_db'], channels=st['channels']))
        out = [preview_from_image(visuals.overview(a), ctx, "overview.png", label)]
        if (ctx.asset.extra or {}).get("loop"):
            seam = dsp.concat([dsp.trim(a, max(0, a.duration - 0.5)), dsp.trim(a, 0, min(0.5, a.duration))])
            out.append(preview_from_image(visuals.waveform(seam, 768, 200), ctx, "loop_seam.png",
                                          tr("loop seam: last 0.5 s + first 0.5 s (should be continuous)")))
        return out

    def critic_guidance(self) -> str:
        return (tr("You cannot hear the audio: judge by the waveform, spectrogram and numbers. Impacts: strong "
                   "attack at the start and short tail. Ambiences: continuous energy without holes. Missing highs = "
                   "muffled sound; energy only in the bass = muddy. Clipping shows up as a flattened top. Music: "
                   "structure with sections and no long silences. If the shape is good and only post work is "
                   "missing (fade, loop, loudness), use audio.edit."))


REFINERS = [SoundRefiner()]
