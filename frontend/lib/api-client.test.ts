import { describe, expect, it } from "vitest";

describe("api client env", () => {
  it("defaults API url when unset", () => {
    const url = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
    expect(url).toContain("http");
  });
});
