import { describe, expect, it, vi } from "vitest";
import { displayStyles, getDisplayStyle, setDisplayStyle, subscribeDisplayStyle } from "./display-style";
import { edgeSegments } from "./cad-three";

describe("CAD display styles", () => {
  it("changes only face visibility and stroke width", () => {
    expect(displayStyles.standard.width).toBe(1.2);
    expect(displayStyles.engineering.width).toBe(2.4);
    expect(displayStyles.clean).toMatchObject({width: 0, faces: true});
    expect(displayStyles.wireframe.faces).toBe(false);
    expect(displayStyles.wireframe.width).toBeGreaterThan(0);
  });

  it("shares a choice across renderers even without persistent storage", () => {
    const listener = vi.fn();
    const unsubscribe = subscribeDisplayStyle(listener);
    try {
      setDisplayStyle("wireframe");
      expect(getDisplayStyle()).toBe("wireframe");
      expect(listener).toHaveBeenCalledOnce();
    } finally {
      unsubscribe();
      setDisplayStyle("standard");
    }
    expect(listener).toHaveBeenCalledOnce();
  });

  it("draws indexed CAD edges without adding triangle diagonals", () => {
    const points = edgeSegments({
      edgePositions: new Float32Array([0,0,0, 1,0,0, 1,1,0]),
      edgeIndices: new Uint32Array([0,1, 1,2]),
    });
    expect([...points]).toEqual([0,0,0, 1,0,0, 1,0,0, 1,1,0]);
  });
});
