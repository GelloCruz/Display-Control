"""Menu bar for the main dashboard. Every item runs something the app already does."""
import tkinter as tk
from tkinter import messagebox

# the same colours as the Camera & Live and Audio Mixer menu bars (menu_bar.py)
BAR, POPUP, TEXT, SELECT, OFF = "#1f2228", "#272a31", "#e6e7ea", "#3864c8", "#777c86"
PRESETS = (("1 min", 60), ("5 min", 300), ("10 min", 600), ("25 min", 1500), ("1 hour", 3600))


def install(app, ui):
    """ui is the main program module: flow(), the timer choices and open_camera()."""
    root = app.root
    font = (ui.UI_FONT, 10)
    bar = tk.Frame(root, bg=BAR)
    bar.pack(side="top", fill="x")

    def popup(parent, fill=None):
        menu = tk.Menu(parent, tearoff=0, bg=POPUP, fg=TEXT, activebackground=SELECT, activeforeground="#ffffff",
                        selectcolor=TEXT, font=font)
        if fill:                                    # rebuilt on every opening, so it is never out of date
            def refill():
                for child in menu.winfo_children():
                    child.destroy()
                menu.delete(0, "end")
                menu.vars = []                      # keeps the tick variables alive
                fill(menu)
            menu.config(postcommand=refill)
        return menu

    def grey(off):
        """Grey text that turns white under the pointer. Not state="disabled": Windows draws that
        embossed, and it cannot be read on a dark menu."""
        return dict(foreground=OFF, activeforeground="#ffffff") if off else {}

    def check(menu, label, value, command, **extra):
        var = tk.BooleanVar(menu, value=bool(value))
        menu.vars.append(var)
        menu.add_checkbutton(label=label, variable=var, command=command, **extra)

    def submenu(menu, label, fill, **extra):
        child = popup(menu, fill)
        menu.add_cascade(label=label, menu=child, **extra)

    def file_menu(m):
        m.add_command(label="Settings…", command=app.open_settings)
        m.add_command(label="Performance (PC specs)…", command=app.open_performance)
        m.add_command(label="Customize dashboard…", command=app.open_customize)
        m.add_separator()
        m.add_command(label="Exit", command=app.quit)

    def view_menu(m):
        for label, key in (("Overview", "overview"), ("Displays", "displays"), ("Timer", "timer"),
                           ("Media", "media")):
            m.add_command(label=label, command=lambda k=key: app.navigate_section(k))
        m.add_separator()
        full = bool(int(root.attributes("-fullscreen")))
        check(m, "Full screen", full, lambda: root.attributes("-fullscreen", not full), accelerator="F11")
        m.add_separator()
        m.add_command(label="Camera & Live", command=lambda: ui.open_camera(app))

    def screen_menu(mon):
        def fill(m):
            for label, mode in (("Timer", "timer"), ("Black", "black"), ("Message…", "message")):
                m.add_command(label=label, command=lambda mode=mode: app.show(mon, mode))
            m.add_command(label="PowerPoint…", command=lambda: app.show_powerpoint(mon))
            m.add_command(label="Media…", command=lambda: app.show_media(mon))
            m.add_command(label="Media Library…", command=lambda: app.open_media_library(mon))
            m.add_command(label="Lyrics…", command=lambda: app.open_lyrics_library(mon))
            m.add_command(label="Bible…", command=lambda: ui.scripture.Library(app, mon))

            def copies(c):
                for other in app.mons:
                    if other.idx != mon.idx:
                        c.add_command(label=app.display_name(other),
                                      command=lambda o=other: app.show(mon, "mirror", o.idx))
            if len(app.mons) > 1:
                submenu(m, "Copy of", copies)
            else:
                m.add_command(label="Copy of", **grey(True))
            m.add_separator()
            m.add_command(label="Duplicate to…", command=lambda: app.duplicate_to_multiple(mon))
            m.add_command(label="Rename…", command=lambda: app.rename_display(mon))
            m.add_command(label="Stop NDI" if mon.idx in app.ndi else "NDI output",
                          command=lambda: ui.ndi_output.toggle(app, mon))
            m.add_command(label="Close", command=lambda: app.close_display(mon.idx))
        return fill

    def displays_menu(m):
        for mon in app.mons:
            main = "  (main)" if mon.is_main else ""
            submenu(m, app.display_name(mon) + main, screen_menu(mon))
        m.add_separator()
        m.add_command(label="Show current PowerPoint", command=app.show_current_powerpoint,
                      **grey(app.ppt_ctl is None))
        m.add_command(label="Identify", command=app.identify)
        m.add_command(label="Refresh", command=app.refresh)
        m.add_command(label="Test mode…", command=app.open_test_mode)
        m.add_separator()
        m.add_command(label="Close all", command=app.close_all)

    def choice_menu(key, choices):
        def fill(m):
            var = tk.StringVar(m, value=app.settings.get(key))
            m.vars.append(var)

            def pick():
                app.settings.set(key, var.get())
                app.settings.save()
                for other, box in app.timer_pickers:
                    if other == key:
                        box.set(var.get())
            for name in choices:
                m.add_radiobutton(label=name, value=name, variable=var, command=pick)
        return fill

    def timer_menu(m):
        m.add_command(label=app.play_btn.cget("text"), command=app.toggle, accelerator="Space")
        m.add_command(label="Reset", command=app.reset, accelerator="R")

        def presets(p):
            for label, seconds in PRESETS:
                p.add_command(label=label, command=lambda s=seconds: app.set_time(s))
        submenu(m, "Set time", presets)
        m.add_separator()
        submenu(m, "Style", choice_menu("timer_style", ui.TIMER_STYLES))
        submenu(m, "Color", choice_menu("timer_color", list(ui.TIMER_COLORS)))
        submenu(m, "When time is up", choice_menu("timer_overtime", ui.TIMER_EFFECTS))
        m.add_separator()
        m.add_command(label="Choose background…", command=app.browse_timer_background)
        m.add_command(label="Clear background", command=app.clear_timer_background)

        def alarm():
            app.sound.set(not app.sound.get())
            app.sound_toggled()
        check(m, "Alarm sound", app.sound.get(), alarm)

    def media_menu(m):
        w = app.active_media()
        idle = grey(not (w and w.player))                          # these do nothing when nothing plays
        play = app.media_play_btn.cget("text").split()[-1]         # without the icon
        m.add_command(label="Media Library…", command=app.open_media_library)
        m.add_separator()
        for label, command in ((play, app.media_toggle), ("Restart", app.media_restart),
                               ("Back 10 seconds", lambda: app.media_skip(-10)),
                               ("Forward 10 seconds", lambda: app.media_skip(10)), ("Stop", app.media_stop)):
            m.add_command(label=label, command=command, **idle)
        m.add_separator()
        for label, var in (("Loop", app.media_loop_var), ("Mute", app.media_mute_var)):
            def flip(var=var):
                var.set(not var.get())
                app.media_options_changed()
            check(m, label, var.get(), flip)

    def remote_menu(m):
        m.add_command(label="Remote access…", command=app.open_remote_access)
        m.add_command(label="Control another PC…", command=app.open_remote_control)
        m.add_command(label="MIDI control…", command=app.open_midi_control)

    def help_menu(m):
        m.add_command(label="Keyboard shortcuts", command=lambda: messagebox.showinfo(
            "Keyboard shortcuts", "Space: start or pause the timer\nR: reset the timer\nF11: full screen\n"
            "Esc: leave full screen, or close a display window", parent=root))
        m.add_command(label="Check for updates", command=app.check_for_updates)
        m.add_separator()
        m.add_command(label=f"Tanghal Deck {ui.APP_VERSION}", **grey(True))

    buttons = []
    for title, fill in (("File", file_menu), ("View", view_menu), ("Displays", displays_menu),
                        ("Timer", timer_menu), ("Media", media_menu), ("Remote", remote_menu),
                        ("Help", help_menu)):
        button = tk.Menubutton(bar, text=title, underline=0, bg=BAR, fg=TEXT, activebackground=SELECT,
                               activeforeground="#ffffff", relief="flat", bd=0, highlightthickness=0,
                               font=font, padx=10, pady=4)
        button["menu"] = popup(button, fill)
        buttons.append(button)
    ui.flow(bar, buttons, right=0, gap=0, pady=0)       # wraps onto a second line in a narrow window
    return bar
