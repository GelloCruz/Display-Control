# Video background performance update

This update asks FFmpeg/ffpyplayer to scale moving-background video frames to the
presentation canvas size before converting and handing them to Pillow/Tk. This avoids
processing the full source resolution (for example, 4K) for a smaller display and
reduces repeated CPU-heavy resizing on the presentation thread.

The existing Pillow resize/crop path remains as a fallback if FFmpeg metadata or
`set_size()` is unavailable. The lyrics preview and projector output behavior are
otherwise unchanged.

Please test with the same video on the control-screen display and projector, then
compare smoothness at the same Windows display resolution and scaling settings.
