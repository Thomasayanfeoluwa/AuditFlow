import { afterEach, describe, expect, it, vi } from "vitest";
import { API_URL, ApiError, fetchConnectors } from "./client";

describe("API network errors", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("reports the failing endpoint and frontend origin when a request gets no response", async () => {
    vi.spyOn(globalThis, "fetch").mockRejectedValue(
      new TypeError("Failed to fetch")
    );

    const requestUrl = new URL(`${API_URL}/connectors`);
    const endpoint = `${requestUrl.origin}${requestUrl.pathname}`;

    const request = fetchConnectors();
    await expect(request).rejects.toBeInstanceOf(ApiError);
    await expect(request).rejects.toMatchObject({
      status: 0,
      message: expect.stringContaining(endpoint),
    });
    await expect(request).rejects.toThrow(window.location.origin);
  });

  it("preserves server-provided connector errors", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(JSON.stringify({ detail: "Connector is not configured" }), {
        status: 400,
        headers: { "Content-Type": "application/json" },
      })
    );

    const request = fetchConnectors();
    await expect(request).rejects.toBeInstanceOf(ApiError);
    await expect(request).rejects.toMatchObject({
      status: 400,
      message: "Connector is not configured",
    });
  });
});
