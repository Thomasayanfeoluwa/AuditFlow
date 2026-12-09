import { act, renderHook } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { useAutoDismiss } from "./useAutoDismiss";

describe("useAutoDismiss", () => {
  afterEach(() => {
    vi.useRealTimers();
  });

  it("dismisses a message after five seconds", () => {
    vi.useFakeTimers();
    const { result } = renderHook(() => useAutoDismiss<string>());

    act(() => result.current.show("Request failed"));
    expect(result.current.message).toBe("Request failed");

    act(() => vi.advanceTimersByTime(4999));
    expect(result.current.message).toBe("Request failed");

    act(() => vi.advanceTimersByTime(1));
    expect(result.current.message).toBeNull();
  });

  it("restarts the timer for a new message and clears it on unmount", () => {
    vi.useFakeTimers();
    const { result, unmount } = renderHook(() => useAutoDismiss<string>());

    act(() => result.current.show("First failure"));
    act(() => vi.advanceTimersByTime(3000));
    act(() => result.current.show("Second failure"));
    expect(vi.getTimerCount()).toBe(1);

    act(() => vi.advanceTimersByTime(4999));
    expect(result.current.message).toBe("Second failure");

    unmount();
    expect(vi.getTimerCount()).toBe(0);
  });
});
