import { describe, expect, it } from "vitest";
import appCss from "./app.css?raw";
import chatPanelCss from "../components/ChatPanel.css?raw";
import swarmPanelCss from "../components/SwarmPanel.css?raw";

function extractCssVar(css: string, name: string): string {
  const escaped = name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
  const match = css.match(new RegExp(`${escaped}:\\s*([^;]+);`));
  if (!match) {
    throw new Error(`CSS custom property ${name} not found`);
  }
  return match[1].trim();
}

function relativeLuminance(hex: string): number {
  const normalized = hex.replace("#", "");
  const channels = [0, 2, 4].map((idx) => {
    const c = parseInt(normalized.slice(idx, idx + 2), 16) / 255;
    return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  return 0.2126 * channels[0] + 0.7152 * channels[1] + 0.0722 * channels[2];
}

function contrastRatio(hexA: string, hexB: string): number {
  const lumA = relativeLuminance(hexA);
  const lumB = relativeLuminance(hexB);
  const lighter = Math.max(lumA, lumB);
  const darker = Math.min(lumA, lumB);
  return (lighter + 0.05) / (darker + 0.05);
}

describe("Light theme styling", () => {
  it("declares light color-scheme and light background tokens", () => {
    expect(appCss).toContain("color-scheme: light;");

    const bgCanvas = extractCssVar(appCss, "--bg-canvas");
    const bgSurface = extractCssVar(appCss, "--bg-surface");
    const bgElevated = extractCssVar(appCss, "--bg-surface-elevated");

    expect(relativeLuminance(bgCanvas)).toBeGreaterThan(0.85);
    expect(relativeLuminance(bgSurface)).toBeGreaterThan(0.95);
    expect(relativeLuminance(bgElevated)).toBeGreaterThan(0.8);
  });

  it("maintains WCAG AA high-contrast text on light surfaces", () => {
    const bgSurface = extractCssVar(appCss, "--bg-surface");
    const bgElevated = extractCssVar(appCss, "--bg-surface-elevated");
    const textPrimary = extractCssVar(appCss, "--text-primary");
    const textSecondary = extractCssVar(appCss, "--text-secondary");
    const errBg = extractCssVar(appCss, "--status-err-bg");
    const errText = extractCssVar(appCss, "--status-err-text");

    expect(contrastRatio(textPrimary, bgSurface)).toBeGreaterThanOrEqual(7);
    expect(contrastRatio(textPrimary, bgElevated)).toBeGreaterThanOrEqual(7);
    expect(contrastRatio(textSecondary, bgSurface)).toBeGreaterThanOrEqual(4.5);
    expect(contrastRatio(errText, errBg)).toBeGreaterThanOrEqual(4.5);
  });

  it("does not leave dark-theme low-contrast pastel text colors in stylesheets", () => {
    expect(appCss).not.toContain("#fecaca");
    expect(chatPanelCss).not.toContain("#fecaca");

    const forbiddenDarkTextColors = [
      "#93c5fd",
      "#fcd34d",
      "#86efac",
      "#fca5a5",
      "#fecaca",
      "#fde68a",
      "#c7d2fe",
    ];
    for (const color of forbiddenDarkTextColors) {
      expect(swarmPanelCss).not.toMatch(
        new RegExp(`(?<!border-)color:\\s*${color}`, "i"),
      );
    }
  });
});
