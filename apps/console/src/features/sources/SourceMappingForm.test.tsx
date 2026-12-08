import { useState } from "react";
import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { SourceSpec } from "../../api/schema.generated";
import { SourceMappingForm } from "./SourceMappingForm";

function Editor({ initial = {} }: { initial?: NonNullable<SourceSpec["mapping"]> }) {
  const [mapping, setMapping] = useState(initial);
  return <><SourceMappingForm kind="http_json" mapping={mapping} onChange={setMapping} /><output aria-label="Emitted mapping">{JSON.stringify(mapping)}</output></>;
}
function emitted() { return JSON.parse(screen.getByLabelText("Emitted mapping").textContent ?? "{}"); }

describe("SourceMappingForm", () => {
  it("keeps an explicitly selected availability column independent of observation time", () => {
    render(<Editor />);
    fireEvent.change(screen.getByLabelText("Observation date — field"), { target: { value: "date" } });
    expect(emitted()).toEqual({ event_time: "date" });
    fireEvent.change(screen.getByLabelText("Available from — field"), { target: { value: "date" } });
    fireEvent.change(screen.getByLabelText("Observation date — field"), { target: { value: "event_date" } });
    expect(emitted()).toEqual({ event_time: "event_date", available_at: "date" });
  });

  it("edits textual missing markers without losing numeric, boolean or null sentinels", () => {
    render(<Editor initial={{ missing_values: { constant: ["", -999, false, null, "NA"] }, custom: { retained: true } }} />);
    fireEvent.change(screen.getByLabelText("Other text markers for missing values (one per line)"), { target: { value: "N/A\nmissing" } });
    expect(emitted()).toEqual({ missing_values: { constant: ["", -999, false, null, "N/A", "missing"] }, custom: { retained: true } });
    fireEvent.click(screen.getByLabelText("JSON null as a missing value"));
    expect(emitted().missing_values.constant).toEqual(["", -999, false, "N/A", "missing"]);
    fireEvent.click(screen.getByLabelText("Empty cell as a missing value"));
    expect(emitted().missing_values.constant).toEqual([-999, false, "N/A", "missing"]);
  });

  it("emits HTTP records path and declared cadence semantics while preserving explicit constants", () => {
    render(<Editor initial={{ revision: { constant: 0 }, value: { constant: null } }} />);
    fireEvent.change(screen.getByLabelText("JSON records path"), { target: { value: "data.rows" } });
    fireEvent.change(screen.getByLabelText("Frequency"), { target: { value: "2h" } });
    fireEvent.change(screen.getByLabelText("Time zone"), { target: { value: "Europe/Rome" } });
    fireEvent.change(screen.getByLabelText("Calendar"), { target: { value: "gregorian" } });
    expect(emitted()).toEqual({ revision: { constant: 0 }, value: { constant: null }, records_path: "data.rows", frequency: { constant: "2h" }, timezone: { constant: "Europe/Rome" }, calendar: { constant: "gregorian" } });
  });
});
