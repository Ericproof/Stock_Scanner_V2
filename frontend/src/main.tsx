/**
 * Browser entry point for the React application.
 * Restores the saved light/dark theme before the initial paint, loads global styles,
 * and mounts the React Router provider into `#root`.
 */

import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { RouterProvider } from "react-router/dom";

import { router } from "./app/router";
import { initializeTheme } from "./app/ThemeSwitch";
import "./app/styles.css";

const root = document.getElementById("root");
if (!root) throw new Error("Missing application root");

initializeTheme();
createRoot(root).render(
  <StrictMode><RouterProvider router={router} /></StrictMode>,
);
