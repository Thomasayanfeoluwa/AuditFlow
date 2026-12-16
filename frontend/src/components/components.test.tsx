import { fireEvent, render, screen } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { ActionCard } from "./ActionCard";
import { DecisionBar } from "./DecisionBar";
import { FieldEditor, InvoiceFormValues } from "./FieldEditor";
import { StatusBadge } from "./StatusBadge";

const BASE_VALUES: InvoiceFormValues = {
  vendor: "Acme Corp",
  invoice_number: "INV-100",
  invoice_date: "2026-04-01",
  currency: "USD",
  subtotal: "100.00",
  tax: "10.00",
  total: "110.00",
};

describe("StatusBadge", () => {
  it("renders plain-language label alongside icon", () => {
    render(<StatusBadge status="auto_approved" />);
    expect(screen.getByText("Approved automatically")).toBeInTheDocument();

    render(<StatusBadge status="needs_review" />);
    expect(screen.getByText("Needs your review")).toBeInTheDocument();
  });
});

describe("FieldEditor", () => {
  it("highlights flagged fields and displays reader quotes", async () => {
    render(
      <FieldEditor
        values={BASE_VALUES}
        initialValues={BASE_VALUES}
        onChange={vi.fn()}
        flags={[
          {
            rule_id: "R4",
            field: "total",
            severity: "hard",
            message: "Subtotal + tax does not match total",
          },
        ]}
        reader1Values={{ total: "110.00" }}
        reader2Values={{ total: "115.00" }}
        reader2Quotes={{
          total: { value: "115.00", quote: "Total Due: $115.00", page: 1 },
        }}
        lineItems={[]}
      />
    );

    expect(screen.getAllByLabelText("Verifying field").length).toBeGreaterThan(0);
    expect(
      await screen.findByText(
        "R4: Subtotal + tax does not match total",
        {},
        { timeout: 2500 }
      )
    ).toBeInTheDocument();
    expect(screen.getByText(/Total Due: \$115\.00/)).toBeInTheDocument();
  });
});

describe("DecisionBar", () => {
  it("blocks Approve when a hard flag exists and no edits were made", () => {
    render(
      <DecisionBar
        flags={[
          {
            rule_id: "R1",
            field: "invoice_number",
            severity: "hard",
            message: "Missing invoice number",
          },
        ]}
        userRole="reviewer"
        hasEdits={false}
        isSubmitting={false}
        onApprove={vi.fn()}
        onModify={vi.fn()}
        onReject={vi.fn()}
      />
    );

    const approveBtn = screen.getByRole("button", { name: /Approve/i });
    expect(approveBtn).toBeDisabled();
  });

  it("blocks R7 duplicate override for reviewers but allows admin with reason", () => {
    const { rerender } = render(
      <DecisionBar
        flags={[
          {
            rule_id: "R7",
            severity: "hard",
            message: "Duplicate invoice",
          },
        ]}
        userRole="reviewer"
        hasEdits={false}
        isSubmitting={false}
        onApprove={vi.fn()}
        onModify={vi.fn()}
        onReject={vi.fn()}
      />
    );

    expect(screen.getByRole("button", { name: /Approve/i })).toBeDisabled();

    rerender(
      <DecisionBar
        flags={[
          {
            rule_id: "R7",
            severity: "hard",
            message: "Duplicate invoice",
          },
        ]}
        userRole="admin"
        hasEdits={false}
        isSubmitting={false}
        onApprove={vi.fn()}
        onModify={vi.fn()}
        onReject={vi.fn()}
      />
    );

    // Still disabled until admin enters a written reason
    const approveAdminBtn = screen.getByRole("button", { name: /Approve/i });
    expect(approveAdminBtn).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/Reason/i), {
      target: { value: "Verified unique credit replacement" },
    });
    expect(approveAdminBtn).toBeEnabled();
  });

  it("allows approving R11/R14 on invoice_date with a written reason, but still blocks non-date R14", () => {
    const { rerender } = render(
      <DecisionBar
        flags={[
          {
            rule_id: "R11",
            field: "invoice_date",
            severity: "hard",
            message: "Ambiguous date(s): 09/03/2026",
          },
          {
            rule_id: "R14",
            field: "invoice_date",
            severity: "hard",
            message: "Readers disagree on invoice_date",
          },
        ]}
        userRole="reviewer"
        hasEdits={false}
        isSubmitting={false}
        onApprove={vi.fn()}
        onModify={vi.fn()}
        onReject={vi.fn()}
      />
    );

    const approveBtn = screen.getByRole("button", { name: /Approve/i });
    expect(approveBtn).toBeDisabled();

    fireEvent.change(screen.getByLabelText(/Reason/i), {
      target: { value: "Confirmed French dd/mm/yyyy date" },
    });
    expect(approveBtn).toBeEnabled();

    rerender(
      <DecisionBar
        flags={[
          {
            rule_id: "R14",
            field: "total",
            severity: "hard",
            message: "Readers disagree on total",
          },
        ]}
        userRole="reviewer"
        hasEdits={false}
        isSubmitting={false}
        onApprove={vi.fn()}
        onModify={vi.fn()}
        onReject={vi.fn()}
      />
    );
    expect(screen.getByRole("button", { name: /Approve/i })).toBeDisabled();
  });

  it("sends instructionMode='note' by default on Modify and 'research' only when Investigator toggle is checked", () => {
    const onModify = vi.fn();
    render(
      <DecisionBar
        flags={[]}
        userRole="reviewer"
        hasEdits={true}
        isSubmitting={false}
        onApprove={vi.fn()}
        onModify={onModify}
        onReject={vi.fn()}
      />
    );

    const instrBox = screen.getByLabelText(/Re-check Instruction/i);
    const toggle = screen.getByLabelText(/Ask AI Investigator to re-check/i);
    const modifyBtn = screen.getByRole("button", { name: /Modify/i });

    fireEvent.change(instrBox, { target: { value: "Fixed vendor spelling" } });
    fireEvent.click(modifyBtn);
    expect(onModify).toHaveBeenLastCalledWith("Fixed vendor spelling", "", "note");

    fireEvent.change(instrBox, { target: { value: "Check page 2 total" } });
    fireEvent.click(toggle);
    fireEvent.click(modifyBtn);
    expect(onModify).toHaveBeenLastCalledWith("Check page 2 total", "", "research");
  });
});

describe("ActionCard", () => {
  it("calls confirm and cancel handlers cleanly", () => {
    const onConfirm = vi.fn();
    const onCancel = vi.fn();

    render(
      <ActionCard
        action={{
          id: "act-1",
          title: "Approve INV-100",
          description: "Confirm approving Acme Corp invoice.",
          status: "pending",
        }}
        onConfirm={onConfirm}
        onCancel={onCancel}
      />
    );

    fireEvent.click(screen.getByRole("button", { name: /Confirm/i }));
    expect(onConfirm).toHaveBeenCalledWith("act-1");

    fireEvent.click(screen.getByRole("button", { name: /Cancel/i }));
    expect(onCancel).toHaveBeenCalledWith("act-1");
  });
});