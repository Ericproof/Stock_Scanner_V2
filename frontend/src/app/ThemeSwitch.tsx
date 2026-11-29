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
    <Field className="ml-auto flex shrink-0 items-center gap-2 text-sm">
      <Label className="cursor-pointer text-slate-600 dark:text-slate-300">夜间模式</Label>
      <Switch
        checked={dark}
        onChange={changeTheme}
        className="group relative inline-flex h-6 w-11 shrink-0 cursor-pointer rounded-full
          bg-slate-400 p-0.5 transition-colors duration-200 focus-visible:outline-2
          focus-visible:outline-offset-2 focus-visible:outline-emerald-600 data-checked:bg-emerald-600"
      >
        <span
          aria-hidden="true"
          className="pointer-events-none size-5 translate-x-0 rounded-full bg-white shadow-xs
            transition-transform duration-200 group-data-checked:translate-x-5"
        />
      </Switch>
    </Field>
  );
}
