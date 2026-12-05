/**
 * Dark-mode toggle component and startup initializer.
 * Uses Headless UI's `Switch`, toggles the `.dark` class on `<html>` for Tailwind CSS,
 * and persists the user's preference in `localStorage`.
 */

import { Field, Label, Switch } from "@headlessui/react";
import { useState } from "react";

const themeKey = "stock-scanner:dark";

/** Read the persisted dark-mode preference, defaulting safely to light mode. */
function readTheme() {
  try {
    return localStorage.getItem(themeKey) === "true";
  } catch {
    return false;
  }
}

/** Toggle the root document class consumed by Tailwind's dark variant. */
function applyTheme(dark: boolean) {
  document.documentElement.classList.toggle("dark", dark);
}

/** Apply the saved preference before React renders the first page. */
export function initializeTheme() {
  applyTheme(readTheme());
}

/** Header switch allowing users to toggle between light and dark themes. */
export function ThemeSwitch() {
  const [dark, setDark] = useState(readTheme);

  function changeTheme(next: boolean) {
    setDark(next);
    applyTheme(next);
    try {
      localStorage.setItem(themeKey, String(next));
    } catch {
      // The switch still works when browser storage is unavailable.
    }
  }

  return (
    <Field className="theme-switch-field">
      <Label className="theme-switch-label">夜间模式</Label>
      <Switch
        checked={dark}
        onChange={changeTheme}
        className="theme-switch-track"
      >
        <span aria-hidden="true" className="theme-switch-thumb" />
      </Switch>
    </Field>
  );
}
