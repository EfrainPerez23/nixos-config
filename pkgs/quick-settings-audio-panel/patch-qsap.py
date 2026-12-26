import sys

libpanel_main_path, extension_path = sys.argv[1], sys.argv[2]


def replace_once(text: str, old: str, new: str, label: str) -> str:
    assert old in text, f"{label} block not found"
    return text.replace(old, new, 1)


# 1) Patch libs/libpanel/main.js:
# - Prevent concurrent double-patching of the same QuickSettings menu while awaiting
#   `quickSettings.__setup_promise` (otherwise a second patch captures the first
#   `PanelGridMenu` / `LibPanel_FullscreenBoxpointer` as `old_menu` and later passes
#   that disposed actor to `quickSettings.setMenu()` on lock/suspend -> SIGSEGV in
#   `_clutter_actor_queue_redraw_full`).
# - Pre-load Dash to Panel's `extension.js` so the `panel` "destroy" handler runs
#   synchronously instead of yielding across `await import(...)` while GNOME Shell
#   is tearing down extensions during screen lock/suspend.
# - Track disposal via explicit `_qsap_destroyed` flags and an idempotent `unpatched`
#   guard so neither `replace_menu()` nor `setMenu()` ever touches a disposed actor.
# - Only remove `PanelMenu.Button._keyController` instead of `clear_actions()`,
#   preserving StFocusManager's internal ClutterKeyController on GNOME Shell 51+.
with open(libpanel_main_path, "r") as f:
    main_js = f.read()

main_js = replace_once(
    main_js,
    "        this.grids = new Map();",
    "        this.grids = new Map();\n        this._qsap_destroyed = false;",
    "constructor this.grids",
)

main_js = replace_once(
    main_js,
    "            const patch_dtp_panels = async (panels) => {\n"
    "                const qsap_panels = [...this.grids.values()].flatMap(panel_grid => panel_grid.remove_all_panels());\n"
    "                for (const panel of panels) {\n"
    "                    await this.patch_menu(panel, \n"
    "                    // biome-ignore lint/style/noNonNullAssertion: if we're here, dash-to-panel is loaded\n"
    "                    this.dash_to_panel_settings.availableMonitors[panel.monitor.index].id);\n"
    "                }\n"
    "                for (const panel of qsap_panels) {\n"
    "                    this.add_panel(panel);\n"
    "                }\n"
    "            };",
    "            const patch_dtp_panels = async (panels) => {\n"
    "                if (this._qsap_destroyed)\n"
    "                    return;\n"
    "                const qsap_panels = [...this.grids.values()].flatMap(panel_grid => (panel_grid._qsap_destroyed ? [] : panel_grid.remove_all_panels()));\n"
    "                for (const panel of panels) {\n"
    "                    if (this._qsap_destroyed)\n"
    "                        return;\n"
    "                    const monitor = this.dash_to_panel_settings?.availableMonitors?.[panel?.monitor?.index];\n"
    "                    if (!monitor)\n"
    "                        continue;\n"
    "                    await this.patch_menu(panel, monitor.id);\n"
    "                }\n"
    "                if (this._qsap_destroyed)\n"
    "                    return;\n"
    "                for (const panel of qsap_panels) {\n"
    "                    this.add_panel(panel);\n"
    "                }\n"
    "            };",
    "patch_dtp_panels",
)

main_js = replace_once(
    main_js,
    "                if (this.dash_to_panel) {\n"
    "                    this.dash_to_panel_settings ??= await import(this.dash_to_panel.dir.get_child(\"panelSettings.js\").get_uri());\n"
    "                }",
    "                if (this.dash_to_panel) {\n"
    "                    this.dash_to_panel_settings ??= await import(this.dash_to_panel.dir.get_child(\"panelSettings.js\").get_uri());\n"
    "                    this.dash_to_panel_ext ??= await import(this.dash_to_panel.dir.get_child(\"extension.js\").get_uri());\n"
    "                }",
    "patch_dash_to_panel pre-load extension.js",
)

main_js = replace_once(
    main_js,
    "    destroy() {\n"
    "        if (global.dashToPanel)",
    "    destroy() {\n"
    "        this._qsap_destroyed = true;\n"
    "        if (global.dashToPanel)",
    "destroy()",
)

old_patch_menu_body = """    async patch_menu(panel, monitor_name) {
        // biome-ignore lint/style/noNonNullAssertion: this should always be set
        const quickSettings = panel.statusArea.quickSettings;
        const menu = quickSettings.menu;
        // prevent double-patch
        // @ts-expect-error: menu isn't supposed to be anything else than QuickSettingsMenu
        if (!(menu instanceof QuickSettingsMenu))
            return menu.box.default_panel;
        const gnome_panel = new Panel("", 2);
        // setting the id after so it's not: `quick-settings-audio-panel@rayzeq.github.io/gnome-shell/main:primary`
        gnome_panel.panel_id = `gnome-shell/main:${monitor_name}`;
        const grid = new PanelGridMenu(menu.sourceActor, menu._arrowAlignment, menu._arrowSide, gnome_panel, this.settings, monitor_name);
        this.grids.set(monitor_name, grid);
        grid.setArrowOrigin(menu._boxPointer._arrowOrigin);
        grid.setSourceAlignment(menu._boxPointer._sourceAlignment);
        // set properties other extensions might expect
        // @ts-expect-error
        grid._dimEffect = gnome_panel._dimEffect;
        // @ts-expect-error
        grid._grid = gnome_panel._grid;
        // @ts-expect-error
        grid._overlay = gnome_panel._overlay;
        // @ts-expect-error
        grid._setDimmed = gnome_panel._setDimmed.bind(gnome_panel);
        // @ts-expect-error
        grid.getFirstItem = gnome_panel.getFirstItem.bind(gnome_panel);
        // @ts-expect-error
        grid.addItem = gnome_panel.addItem.bind(gnome_panel);
        // @ts-expect-error
        grid.insertItemBefore = gnome_panel.insertItemBefore.bind(gnome_panel);
        // @ts-expect-error
        grid._completeAddItem = gnome_panel._completeAddItem.bind(gnome_panel);
        // the menu is initialized in an async function, we need to wait for it to finish,
        // otherwise we risk patching it midway and breaking everything.
        // note that it is only necessary when dash-to-panel is enabled after QSAP,
        // because we patch the menus it creates instantly after their creation
        // @ts-expect-error: hack
        if (quickSettings.__setup_promise)
            await quickSettings.__setup_promise;
        const old_menu = this.replace_menu(panel, quickSettings, grid);
        this.move_quick_settings(old_menu, gnome_panel);
        this.add_panel(gnome_panel, [monitor_name, 0, 0]);
        const handler_id = this.connect("destroy", () => {
            old_menu.disconnect_object(this);
            panel.disconnect_object(this);
            this.move_quick_settings(gnome_panel, old_menu);
            this.replace_menu(panel, quickSettings, old_menu);
            grid.destroy();
            return false;
        });
        old_menu.connect_object("destroy", () => {
            this.disconnect(handler_id);
        }, this);
        // Dash-to-panel caches menus (even between extension restarts), so they're never
        // destroyed, however the panel are destroyed.
        // It's not really worth unpatching the menu, so we just destroy it.
        panel.connect_object("destroy", async () => {
            this.disconnect(handler_id);
            old_menu.disconnect_object(this);
            this.grids.delete(monitor_name);
            for (const panel of grid.remove_all_panels()) {
                this.add_panel(panel);
            }
            try {
                if (!this.dash_to_panel)
                    return;
                const dash_to_panel = await import(this.dash_to_panel.dir.get_child("extension.js").get_uri());
                // Dash-to-panel is installed but wasn't ever enabled
                if (!dash_to_panel.PERSISTENTSTORAGE)
                    return;
                // Gnome shell is being shut down, don't do anything
                if (gnome_panel.is_destroyed && monitor_name === "primary")
                    return;
                const index = dash_to_panel.PERSISTENTSTORAGE.quickSettings.indexOf(grid);
                this.move_quick_settings(gnome_panel, old_menu);
                this.replace_menu(null, quickSettings, old_menu);
                grid.destroy();
                dash_to_panel.PERSISTENTSTORAGE.quickSettings[index] = old_menu;
            }
            catch (e) {
                console.error(e);
            }
        }, this);
        return gnome_panel;
    }"""

new_patch_menu_body = """    async patch_menu(panel, monitor_name) {
        const quickSettings = panel?.statusArea?.quickSettings;
        if (!quickSettings?.menu || quickSettings._qsap_destroyed || this._qsap_destroyed)
            return null;
        if (quickSettings.__qsap_patching)
            return null;
        quickSettings.__qsap_patching = true;
        try {
            // Wait for indicator setup BEFORE checking instanceof / creating grid so
            // concurrent patch_menu() calls can never double-patch the same quickSettings.
            // @ts-expect-error: hack
            if (quickSettings.__setup_promise)
                await quickSettings.__setup_promise;
            if (this._qsap_destroyed || quickSettings._qsap_destroyed || panel._qsap_destroyed)
                return null;
            const menu = quickSettings.menu;
            if (!menu || menu._qsap_destroyed)
                return null;
            // prevent double-patch
            // @ts-expect-error: menu isn't supposed to be anything else than QuickSettingsMenu
            if (!(menu instanceof QuickSettingsMenu))
                return menu.box?.default_panel ?? null;
            if (!quickSettings._qsap_destroy_hooked) {
                quickSettings._qsap_destroy_hooked = true;
                quickSettings.connect("destroy", () => {
                    quickSettings._qsap_destroyed = true;
                });
            }
            if (!menu._qsap_destroy_hooked) {
                menu._qsap_destroy_hooked = true;
                const menuActor = menu.actor;
                menuActor?.connect("destroy", () => {
                    menuActor._qsap_destroyed = true;
                    menu._qsap_destroyed = true;
                });
            }
            const gnome_panel = new Panel("", 2);
            gnome_panel._qsap_destroyed = false;
            gnome_panel.connect("destroy", () => {
                gnome_panel._qsap_destroyed = true;
            });
            // setting the id after so it's not: `quick-settings-audio-panel@rayzeq.github.io/gnome-shell/main:primary`
            gnome_panel.panel_id = `gnome-shell/main:${monitor_name}`;
            const grid = new PanelGridMenu(menu.sourceActor, menu._arrowAlignment, menu._arrowSide, gnome_panel, this.settings, monitor_name);
            grid._qsap_destroyed = false;
            const gridActor = grid.actor;
            grid.connect("destroy", () => {
                grid._qsap_destroyed = true;
            });
            gridActor?.connect("destroy", () => {
                gridActor._qsap_destroyed = true;
                grid._qsap_destroyed = true;
            });
            this.grids.set(monitor_name, grid);
            grid.setArrowOrigin(menu._boxPointer._arrowOrigin);
            grid.setSourceAlignment(menu._boxPointer._sourceAlignment);
            // set properties other extensions might expect
            // @ts-expect-error
            grid._dimEffect = gnome_panel._dimEffect;
            // @ts-expect-error
            grid._grid = gnome_panel._grid;
            // @ts-expect-error
            grid._overlay = gnome_panel._overlay;
            // @ts-expect-error
            grid._setDimmed = gnome_panel._setDimmed.bind(gnome_panel);
            // @ts-expect-error
            grid.getFirstItem = gnome_panel.getFirstItem.bind(gnome_panel);
            // @ts-expect-error
            grid.addItem = gnome_panel.addItem.bind(gnome_panel);
            // @ts-expect-error
            grid.insertItemBefore = gnome_panel.insertItemBefore.bind(gnome_panel);
            // @ts-expect-error
            grid._completeAddItem = gnome_panel._completeAddItem.bind(gnome_panel);
            const old_menu = this.replace_menu(panel, quickSettings, grid);
            if (!old_menu || !(old_menu instanceof QuickSettingsMenu)) {
                this.grids.delete(monitor_name);
                if (!grid._qsap_destroyed)
                    grid.destroy();
                return null;
            }
            this.move_quick_settings(old_menu, gnome_panel);
            this.add_panel(gnome_panel, [monitor_name, 0, 0]);
            let unpatched = false;
            const restore_menu = (target_panel) => {
                if (!quickSettings._qsap_destroyed && !old_menu._qsap_destroyed && (old_menu instanceof QuickSettingsMenu) && quickSettings.menu === grid) {
                    if (!gnome_panel._qsap_destroyed)
                        this.move_quick_settings(gnome_panel, old_menu);
                    this.replace_menu(target_panel, quickSettings, old_menu);
                }
                if (!grid._qsap_destroyed)
                    grid.destroy();
            };
            const handler_id = this.connect("destroy", () => {
                if (unpatched)
                    return false;
                unpatched = true;
                if (!old_menu._qsap_destroyed)
                    old_menu.disconnect_object(this);
                if (!panel._qsap_destroyed)
                    panel.disconnect_object(this);
                restore_menu(panel._qsap_destroyed ? null : panel);
                return false;
            });
            old_menu.connect_object("destroy", () => {
                old_menu._qsap_destroyed = true;
                if (!unpatched) {
                    unpatched = true;
                    this.disconnect(handler_id);
                }
            }, this);
            // Dash-to-panel caches menus (even between extension restarts), so they're never
            // destroyed, however the panel are destroyed.
            // Run synchronously (using pre-loaded dash_to_panel_ext) so lock/suspend teardown
            // never resumes an async continuation after actors have been disposed.
            panel.connect_object("destroy", () => {
                panel._qsap_destroyed = true;
                if (unpatched)
                    return;
                unpatched = true;
                this.disconnect(handler_id);
                if (!old_menu._qsap_destroyed)
                    old_menu.disconnect_object(this);
                this.grids.delete(monitor_name);
                if (!grid._qsap_destroyed) {
                    for (const p of grid.remove_all_panels()) {
                        if (!this._qsap_destroyed && this.grids.get("primary"))
                            this.add_panel(p);
                    }
                }
                try {
                    const dash_to_panel = this.dash_to_panel_ext;
                    // Dash-to-panel is installed but wasn't ever enabled
                    if (!dash_to_panel?.PERSISTENTSTORAGE) {
                        if (!grid._qsap_destroyed)
                            grid.destroy();
                        return;
                    }
                    // Gnome shell is being shut down, don't do anything
                    if (gnome_panel._qsap_destroyed && monitor_name === "primary")
                        return;
                    const qsList = dash_to_panel.PERSISTENTSTORAGE.quickSettings;
                    const index = Array.isArray(qsList) ? qsList.indexOf(grid) : -1;
                    restore_menu(null);
                    if (index !== -1)
                        qsList[index] = old_menu;
                }
                catch (e) {
                    console.error(e);
                }
            }, this);
            return gnome_panel;
        }
        finally {
            quickSettings.__qsap_patching = false;
        }
    }"""

main_js = replace_once(main_js, old_patch_menu_body, new_patch_menu_body, "patch_menu()")

old_replace_menu = """    replace_menu(panel, quick_settings, new_menu) {
        const old_menu = quick_settings.menu;
        if (panel) {
            // undo changes done by `Panel._onMenuSet`
            // @ts-expect-error: PanelGridMenu is invalid because we override some of its properties
            panel.menuManager.removeMenu(old_menu);
            // @ts-expect-error: property set by `Panel`
            delete old_menu._openChangedConnected;
            old_menu.disconnect_object(panel);
        }
        // undo changes done by `PanelMenuButton.setMenu`
        old_menu.actor.remove_style_class_name("panel-menu");
        // there should be only one id, but let's be careful
        for (const id of old_menu._signalConnectionsByName?.["open-state-changed"] || [])
            old_menu.disconnect(id);
        // only remove the key controller added by `setMenu`: the menu actor also holds actions we
        // don't own (e.g. the controller `St.FocusManager` adds to focus groups), and freeing those
        // makes the shell crash when the actor is destroyed
        // @ts-expect-error: private property of `PanelMenuButton`
        old_menu.actor.remove_action(quick_settings._keyController);
        Main.layoutManager.uiGroup.remove_child(old_menu.actor);
        // undo changes done by `QuickSettingsMenu`
        Main.layoutManager.disconnect_object(old_menu);
        // @ts-expect-error: prevent old_menu from being destroyed, but is technically invalid
        delete quick_settings.menu;
        quick_settings.setMenu(new_menu);
        Main.layoutManager.connect_object("system-modal-opened", () => new_menu.close(), new_menu);
        // dash-to-panel won't automatically add our new popup in its manager like gnome-shell does
        if (panel && "_setPanelMenu" in panel) {
            // @ts-expect-error: PanelGridMenu is invalid because we override some of its properties
            panel.menuManager.addMenu(new_menu);
        }
        return old_menu;
    }"""

new_replace_menu = """    replace_menu(panel, quick_settings, new_menu) {
        if (!quick_settings || quick_settings._qsap_destroyed || !new_menu || new_menu._qsap_destroyed || !new_menu.actor || new_menu.actor._qsap_destroyed)
            return null;
        const old_menu = quick_settings.menu;
        if (old_menu && !old_menu._qsap_destroyed) {
            if (panel) {
                // undo changes done by `Panel._onMenuSet`
                // @ts-expect-error: PanelGridMenu is invalid because we override some of its properties
                panel.menuManager.removeMenu(old_menu);
                // @ts-expect-error: property set by `Panel`
                delete old_menu._openChangedConnected;
                old_menu.disconnect_object(panel);
            }
            if (old_menu.actor && !old_menu.actor._qsap_destroyed) {
                // undo changes done by `PanelMenuButton.setMenu`
                old_menu.actor.remove_style_class_name("panel-menu");
                // Only remove PanelMenu.Button's _keyController so StFocusManager's
                // internal ClutterKeyController (GNOME 51+) is preserved.
                if (quick_settings._keyController?.get_actor?.() === old_menu.actor)
                    old_menu.actor.remove_action(quick_settings._keyController);
                if (old_menu.actor.get_parent() === Main.layoutManager.uiGroup)
                    Main.layoutManager.uiGroup.remove_child(old_menu.actor);
            }
            // there should be only one id, but let's be careful
            for (const id of old_menu._signalConnectionsByName?.["open-state-changed"] || [])
                old_menu.disconnect(id);
            // undo changes done by `QuickSettingsMenu`
            Main.layoutManager.disconnect_object(old_menu);
        }
        // Detach _keyController if still attached to another live actor
        const kcActor = quick_settings._keyController?.get_actor?.();
        if (kcActor && !kcActor._qsap_destroyed)
            kcActor.remove_action(quick_settings._keyController);
        // Ensure new_menu.actor is detached before PanelMenu.Button.setMenu() adds it to uiGroup
        new_menu.actor.get_parent()?.remove_child(new_menu.actor);
        // @ts-expect-error: prevent old_menu from being destroyed, but is technically invalid
        delete quick_settings.menu;
        quick_settings.setMenu(new_menu);
        Main.layoutManager.connect_object("system-modal-opened", () => new_menu.close(), new_menu);
        // dash-to-panel won't automatically add our new popup in its manager like gnome-shell does
        if (panel && "_setPanelMenu" in panel) {
            // @ts-expect-error: PanelGridMenu is invalid because we override some of its properties
            panel.menuManager.addMenu(new_menu);
        }
        return old_menu;
    }"""

main_js = replace_once(main_js, old_replace_menu, new_replace_menu, "replace_menu()")

main_js = replace_once(
    main_js,
    "    move_quick_settings(old_menu, new_menu) {\n"
    "        for (const item of old_menu.getItems()) {",
    "    move_quick_settings(old_menu, new_menu) {\n"
    "        if (!old_menu || old_menu._qsap_destroyed || !new_menu || new_menu._qsap_destroyed)\n"
    "            return;\n"
    "        if (typeof old_menu?.getItems !== \"function\" || typeof new_menu?.addItem !== \"function\")\n"
    "            return;\n"
    "        for (const item of old_menu.getItems()) {",
    "move_quick_settings()",
)

with open(libpanel_main_path, "w") as f:
    f.write(main_js)

# 2) Patch extension.js: guard lookup_device_from_stream() against null
with open(extension_path, "r") as f:
    ext_js = f.read()

old_device_patch = (
    '        slider._qsap_callback = slider._control.connect(signal_name, () => {\n'
    '            const device_id = slider._control.lookup_device_from_stream(slider._stream).get_id();\n'
    '            slider._qsap_binding?.unbind();\n'
    '            // using the item\'s text allow for compatibility with extensions that changes it, let\'s hope this won\'t break\n'
    '            slider._qsap_binding = slider._deviceItems\n'
    '                .get(device_id)\n'
    '                .label.bind_property("text", label, "text", GObject.BindingFlags.SYNC_CREATE);\n'
    '        });\n'
    '        if (slider._stream) {\n'
    '            const device_id = slider._control.lookup_device_from_stream(slider._stream).get_id();\n'
    '            slider._qsap_binding = slider._deviceItems\n'
    '                .get(device_id)\n'
    '                .label.bind_property("text", label, "text", GObject.BindingFlags.SYNC_CREATE);\n'
    '        }'
)
new_device_patch = (
    '        slider._qsap_callback = slider._control.connect(signal_name, () => {\n'
    '            const device = slider._stream && slider._control.lookup_device_from_stream(slider._stream);\n'
    '            const device_item = device && slider._deviceItems.get(device.get_id());\n'
    '            slider._qsap_binding?.unbind();\n'
    '            // using the item\'s text allow for compatibility with extensions that changes it, let\'s hope this won\'t break\n'
    '            slider._qsap_binding = device_item?.label.bind_property("text", label, "text", GObject.BindingFlags.SYNC_CREATE);\n'
    '        });\n'
    '        if (slider._stream) {\n'
    '            const device = slider._stream && slider._control.lookup_device_from_stream(slider._stream);\n'
    '            const device_item = device && slider._deviceItems.get(device.get_id());\n'
    '            slider._qsap_binding = device_item?.label.bind_property("text", label, "text", GObject.BindingFlags.SYNC_CREATE);\n'
    '        }'
)

ext_js = replace_once(ext_js, old_device_patch, new_device_patch, "lookup_device_from_stream")

with open(extension_path, "w") as f:
    f.write(ext_js)
