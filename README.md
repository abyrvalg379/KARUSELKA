# KARUSELKA

![KARUSELKA](cover.png)

*Документация на русском: [README.ru.md](README.ru.md)*

Fast camera turntable rig for Blender 3.6+ / 4.2+ / 5.x. Pick an object, press **Create Rig** —
a camera orbits it on linear keyframes, ready to scrub or render as a showreel
turntable.

**Blender 3.6+ / 4.2+ · Author: Maksim Kovalev**

Pairs with [LAMPOCHKA](https://github.com/abyrvalg379/lampochka):
light preset + KARUSELKA turntable = model showcase in two minutes.

## Save Preview MP4 1.5.5

Choose **Save Preview MP4** below Preview and select a filename. Blender captures every frame from the rig camera in Solid using scene FPS and scaled resolution (rounded down to even dimensions). H.264, no audio. Existing files get a numbered alternative. The panel shows capture and encoding progress. Use **Cancel** or **Esc** at either stage. **Open Folder** shows the last exported file’s directory. A separate factory-startup Blender process assembles the captured PNGs using the built-in H.264 encoder. No standalone FFmpeg is needed. The add-on checks free space first. Changing scene, editing model transforms or saving cancels the export. Avoid editing during capture.

![KARUSELKA](panel.png)

![Cancel](capture.png)

![Open Folder](done.png)

## Preview 1.5.2

Create a rig and click Preview beside Render. Solid viewport playback runs frames 1…N once, using Frames and Rounds. Use Rounds = 1 for a full revolution. Preview uses the current scene aspect and does not apply output presets. Heavy scenes may run below target FPS.

Stop with Stop Preview, Esc or Space. The previous frame, camera and view are restored. No files are written. Stop normal timeline playback before starting Preview.

## Optical Center 1.5.1

Camera > Optical Center defaults to on. With Bounds, one fixed Shift Y balances the minimum upper and lower margins over a complete orbit. Individual frames can differ. Automatic profile fitting with Elevation also adjusts distance to respect Padding. Manual Radius stays fixed. Cursor mode disables the shift. Reframe Camera refreshes existing bounds and resets Radius to Auto.

## Auto Turntable 1.5.0

Select a model and press Auto Turntable. Collection takes priority over selected objects and their descendants, followed by Target. The button builds or replaces a rig and previews frame one. Render separately. Seconds sets the next automatic revolution, rounded to frames (default 5 seconds).

- Best Angle scores 24 azimuths and five elevations by projection, depth and proportions. It does not identify a semantic front.
- Viewport uses view direction and perspective lens. Orthographic views keep the panel lens. Pan and roll are ignored.
- Auto uses Bounds, one seamless turn, Auto Clip and automatic distance. Padding replaces Margin for profile fitting. Camera and Object modes are supported.
- Fitting uses viewport geometry on frame one, falling back to bounds for curves and meshes beyond a two-million-vertex budget. Check the full orbit for deformation, visibility changes or render-only differences.

## Sidebar in 1.4.4

Subject, Camera and Animation start open. Expand Shot Presets, Output and Advanced using the disclosure arrows. Advanced contains Use Elevation, Margin, DoF, Keep Settings and Auto Clip. Status, mode, rig controls and render stay above the sections.

## Camera in 1.4.3

- Default 3/4 uses −45° azimuth, 15° elevation and 50 mm. Spin starts with the original subject orientation. Rebuild active 1.4.2 rigs once via Create Rig.
- **Match Viewport** takes view direction and perspective lens, retaining the panel lens in orthographic view. The rig centers and levels the shot and fits the orbit. Pan, roll and viewport zoom are ignored. Creates a rig if needed and goes to frame 1.
- **Reframe Camera** refreshes bounds at the current frame and resets Radius to Auto. Padding is the minimum inset per edge for a static orbit. Margin sets a distance floor. Disable Use Elevation for manual height. Top uses 89.9° for stable tracking.

## Features

- One click: rig + keyframes, live immediately
- Two modes: **Camera** orbits the object, or **Object** spins on its axis
  with a static camera. In Object mode the model's hierarchy root is parented
  to a `KARUSELKA_Empty` (if the target already has a parent, that parent
  chain root is used); Remove Rig restores the hierarchy
- **Assembly scope**: point **Collection** at the model's root collection to
  turntable the whole model — bbox, auto radius and rotation center come
  from every object inside
- The rig camera becomes the active scene camera (Numpad 0 / render);
  Remove Rig puts your previous active camera back
- Constant rotation speed — interpolation is forced to LINEAR
  (bezier easing is the classic turntable mistake)
- Auto radius fits a complete orbit using the lens and output aspect. Size × Margin sets the minimum.
- Camera settings right in the panel: Lens, DoF, near/far clip (Blender
  defaults) — edits apply to the rig camera live
- **Shot presets**: 3/4 / Front / Side / Top / Hero (start angle + camera
  height as a fraction of the orbit radius) — one click each
- **User presets**: save the current rig setup as .json into a folder of
  your choice (Preferences > Presets Folder), pick it up live from the panel
- Radius/Margin/Height move the camera live too
- **Start Angle**: where the orbit begins at frame 1 (Front = -90)
- **Output presets**: Resolution (Square 1080 / 1080p / 1440p / 4K / 2048x858 / Scene),
  Samples (Draft / Normal / High / Scene) and Format (PNG frames / MP4 / WebM),
  applied on Render Turntable; the turntable is named `<asset>_turntable`
  automatically (asset = the .blend project name, fallback: collection
  or target name); **Center** = Bounds
  or the 3D cursor as the rotation center
- Frames/Rounds/Dir edits retime the rig live: the last keyframe slides to
  the new end and the timeline follows — no rebuild needed
- Create Rig uses panel settings. **Keep Settings** carries direct rig camera edits across rebuilds.
- Auto Clip adjusts near and far planes using distance and bounds.
- **Render Turntable** — non-blocking animation render to `//turntable/`,
  warns if the scene has no lights
- **Remove Rig** deletes only what KARUSELKA created; your camera survives
- One rig at a time: repeating Create Rig rebuilds it, never stacks

## Install

Download `karuselka_extension.zip` (Blender 4.2+) or `karuselka_legacy.zip` (3.6–4.1) from the [latest release](https://github.com/abyrvalg379/karuselka/releases/latest).

- Blender 4.2+ — Edit > Preferences > Add-ons > Install from Disk (arrow menu)
  > `karuselka_extension.zip`
- Blender 3.6 – 4.1 — same dialog, `karuselka_legacy.zip`

## Usage

1. N-panel > **KARUSELKA** > pick a Target (or just select an object)
2. **Create Rig** — the camera is already orbiting, scrub the timeline
3. **Render Turntable** — renders frames `1..N` to the output path

### Parameters

| Parameter | Meaning |
|-----------|---------|
| Mode | Camera = orbit around the object; Object = the object spins, camera static |
| Target | object to turntable (falls back to the active object) |
| Collection | turntable everything inside (overrides the Target) |
| Camera | optional perspective template |
| Frames | frames per full revolution; fps comes from the scene |
| Rounds | revolutions, fractional allowed |
| Center | rotation center: scope bounds middle or the 3D cursor |
| Start Angle | orbit angle at frame 1 |
| Shot presets | built-in one-click setups + user .json presets |
| Resolution / Samples / Format | output presets; Scene = keep as is. 2048x858 in Resolution |
| Radius | orbit distance; 0 = automatic framing |
| Margin | auto-radius multiplier (default 2.5) |
| Height | camera height relative to the object center |
| Dir | rotation direction viewed from above |
| Lens / DoF / Clip | rig camera settings, applied live |
| Auto Clip | near/far clip follow the orbit distance; off = manual clips |
| Keep Settings | rebuild inherits the previous camera instead of defaults |
| Output | render path, default `//turntable/` |

### Version 1.4.2 notes

- Camera Template supplies optics to a dedicated camera. Animation, lens shift, parenting and constraints stay on the original. Explicit panel settings take precedence at creation.
- Rebuild after changing Mode, Target, Collection, Camera Template, geometry or collection membership. Auto framing uses static frame-one bounds. A positive Radius overrides framing.
- For Object mode select the complete hierarchy using Collection. Use Camera mode if the root includes unrelated branches or is shared with another scene. Remove Rig removes spin and restores the former range and frame.
- Seamless Loop places the final key at N+1 for whole revolutions. Partial turns end at N.
- Render Turntable uses a temporary scene, the rig camera and step 1. Avoid saving the project during rendering. Matching output filenames may be overwritten.
- Remove any active 1.4.1 rig with its original version before upgrading. The old marker alone cannot authorize deletion.

## License

GPL-3.0-or-later — see [LICENSE](LICENSE). © Maksim Kovalev
