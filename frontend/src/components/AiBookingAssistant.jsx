import { useState } from "react";
import axiosClient from "../api/axiosClient";
import { useAuth } from "../context/AuthContext";
import { launchRazorpayPayment } from "../utils/razorpayCheckout";

const SAMPLE_PROMPT =
  "Book a 3AC lower berth ticket on Mumbai Rajdhani for tomorrow for Rahul, 28, Male";

export default function AiBookingAssistant({ onPaymentReady, onBookingConfirmed }) {
  const { user, openAuthModal } = useAuth();
  const [open, setOpen] = useState(false);
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState([
    {
      role: "assistant",
      content:
        "Hi! Tell me your journey and passenger details naturally (or upload/paste a CSV list) — I'll check live availability across SL, 3A, and 2A, lock the fastest confirmed seat, and launch Razorpay checkout.",
    },
  ]);
  const [pendingItinerary, setPendingItinerary] = useState(null);
  const [lastAvailability, setLastAvailability] = useState(null);
  const [loading, setLoading] = useState(false);

  const sendMessage = async (textToSend, confirmBooking = false) => {
    const trimmed = textToSend.trim();
    if (!trimmed) return;
    if (!user) {
      openAuthModal();
      return;
    }

    const updatedHistory = [...messages, { role: "user", content: trimmed }];
    setMessages(updatedHistory);
    if (!confirmBooking) setInput("");
    setLoading(true);

    try {
      const { data } = await axiosClient.post("/ai/chat", {
        message: trimmed,
        history: messages.slice(-6),
        pending_itinerary: pendingItinerary,
        confirm_booking: confirmBooking,
      });

      setMessages((prev) => [...prev, { role: "assistant", content: data.reply }]);
      setLastAvailability(data.availability || null);

      if (data.action?.type === "CONFIRM_ITINERARY" && data.action.pending_itinerary) {
        setPendingItinerary(data.action.pending_itinerary);
      } else if (data.action?.type === "OPEN_PAYMENT" && data.action.booking) {
        setPendingItinerary(null);
        const lockedBooking = data.action.booking;
        const trainSummary = data.action.train_summary;

        // One-Click Payment Trigger: open Razorpay Checkout immediately when keys are configured
        if (data.action.auto_trigger_razorpay) {
          try {
            await launchRazorpayPayment({
              pnr: lockedBooking.pnr,
              description: `PNR ${lockedBooking.pnr} • ${trainSummary?.train_number || ""} ${trainSummary?.train_name || ""}`,
              user,
              onSuccess: (verified) => {
                setMessages((prev) => [
                  ...prev,
                  {
                    role: "assistant",
                    content: `Payment verified! Ticket CONFIRMED for PNR ${verified.pnr}.`,
                  },
                ]);
                onBookingConfirmed?.(verified, trainSummary);
              },
              onError: (errMsg) => {
                setMessages((prev) => [
                  ...prev,
                  {
                    role: "assistant",
                    content: `Razorpay note: ${errMsg}. Opening checkout screen so you can retry or use Simulated Dev Mode.`,
                  },
                ]);
                onPaymentReady?.(lockedBooking, trainSummary);
              },
            });
          } catch {
            onPaymentReady?.(lockedBooking, trainSummary);
          }
        } else {
          // Razorpay keys not in backend/.env -> open CheckoutModal pre-loaded at Step 2 Payment
          onPaymentReady?.(lockedBooking, trainSummary);
        }
      } else {
        setPendingItinerary(null);
      }
    } catch (err) {
      setMessages((prev) => [
        ...prev,
        {
          role: "assistant",
          content: err.response?.data?.detail || "AI Agent could not process your request.",
        },
      ]);
    } finally {
      setLoading(false);
    }
  };

  const handleFileUpload = async (e) => {
    const file = e.target.files?.[0];
    if (!file) return;
    const text = await file.text();
    setInput((prev) => (prev ? `${prev}\n${text.trim()}` : text.trim()));
    e.target.value = "";
  };

  return (
    <>
      {!open && (
        <button onClick={() => setOpen(true)} style={styles.fab}>
          🤖 AI Booking Agent
        </button>
      )}

      {open && (
        <div style={styles.panel}>
          <div style={styles.header}>
            <div>
              <strong>🤖 IRCTC AI Booking Agent</strong>
              <div style={{ fontSize: "11px", opacity: 0.85 }}>
                Auto-search • Smart Class Pick • One-Click Razorpay
              </div>
            </div>
            <button onClick={() => setOpen(false)} style={styles.closeBtn}>✕</button>
          </div>

          <div style={styles.quickBar}>
            <button
              type="button"
              onClick={() => setInput(SAMPLE_PROMPT)}
              style={styles.sampleBtn}
            >
              ✨ Try Sample Prompt
            </button>
            <label style={styles.uploadLabel}>
              📄 Paste/Upload CSV
              <input type="file" accept=".txt,.csv" onChange={handleFileUpload} style={{ display: "none" }} />
            </label>
          </div>

          <div style={styles.chatBody}>
            {messages.map((m, idx) => (
              <div
                key={idx}
                style={{
                  ...styles.bubble,
                  alignSelf: m.role === "user" ? "flex-end" : "flex-start",
                  background: m.role === "user" ? "#213d77" : "#f1f5f9",
                  color: m.role === "user" ? "#fff" : "#1e293b",
                }}
              >
                {m.content}
              </div>
            ))}

            {lastAvailability && (
              <div style={styles.availRow}>
                {lastAvailability.map((c) => (
                  <span
                    key={c.coach_class}
                    style={{
                      ...styles.availChip,
                      background:
                        c.availability_type === "AVAILABLE"
                          ? "#dcfce7"
                          : c.availability_type === "RAC"
                          ? "#fef3c7"
                          : "#fee2e2",
                    }}
                  >
                    <strong>{c.coach_class}</strong>: {c.status_label} (₹{c.fare})
                  </span>
                ))}
              </div>
            )}

            {pendingItinerary && (
              <div style={styles.confirmCard}>
                <div style={{ fontSize: "12px", marginBottom: "8px" }}>
                  <strong>Ready to Lock:</strong> {pendingItinerary.train_number} {pendingItinerary.train_name} •{" "}
                  <strong>{pendingItinerary.coach_class}</strong> ({pendingItinerary.status_label}) •{" "}
                  ₹{pendingItinerary.total_fare}
                </div>
                <button
                  type="button"
                  disabled={loading}
                  onClick={() => sendMessage("Confirm & Lock Seat", true)}
                  style={styles.confirmBtn}
                >
                  {loading ? "Locking Seat..." : "🔒 Confirm, Lock Seat & Pay →"}
                </button>
              </div>
            )}
          </div>

          <form
            onSubmit={(e) => {
              e.preventDefault();
              sendMessage(input, false);
            }}
            style={styles.inputRow}
          >
            <textarea
              rows={2}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              placeholder="e.g., Book 3AC lower berth on Mumbai Rajdhani tomorrow for Rahul, 28, Male"
              style={styles.textarea}
            />
            <button type="submit" disabled={loading || !input.trim()} style={styles.sendBtn}>
              {loading ? "..." : "Send"}
            </button>
          </form>
        </div>
      )}
    </>
  );
}

const styles = {
  fab: {
    position: "fixed",
    bottom: "24px",
    right: "24px",
    background: "linear-gradient(135deg, #213d77, #fb792b)",
    color: "#fff",
    border: "none",
    borderRadius: "999px",
    padding: "12px 20px",
    fontWeight: "bold",
    fontSize: "14px",
    cursor: "pointer",
    boxShadow: "0 8px 24px rgba(0,0,0,0.22)",
    zIndex: 900,
  },
  panel: {
    position: "fixed",
    bottom: "20px",
    right: "20px",
    width: "400px",
    maxWidth: "calc(100vw - 24px)",
    height: "520px",
    maxHeight: "calc(100vh - 40px)",
    background: "#fff",
    borderRadius: "12px",
    boxShadow: "0 14px 36px rgba(0,0,0,0.24)",
    display: "flex",
    flexDirection: "column",
    overflow: "hidden",
    zIndex: 950,
    border: "1px solid #cbd5e1",
  },
  header: {
    background: "#213d77",
    color: "#fff",
    padding: "12px 14px",
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
  },
  closeBtn: { background: "none", border: "none", color: "#fff", fontSize: "16px", cursor: "pointer" },
  quickBar: {
    display: "flex",
    justifyContent: "space-between",
    padding: "6px 10px",
    background: "#f8fafc",
    borderBottom: "1px solid #e2e8f0",
  },
  sampleBtn: {
    background: "#eef2ff",
    border: "1px solid #c7d2fe",
    color: "#1e3a8a",
    fontSize: "11px",
    padding: "4px 8px",
    borderRadius: "6px",
    cursor: "pointer",
    fontWeight: "bold",
  },
  uploadLabel: {
    background: "#fff",
    border: "1px solid #cbd5e1",
    color: "#334155",
    fontSize: "11px",
    padding: "4px 8px",
    borderRadius: "6px",
    cursor: "pointer",
  },
  chatBody: {
    flex: 1,
    overflowY: "auto",
    padding: "12px",
    display: "flex",
    flexDirection: "column",
    gap: "8px",
  },
  bubble: {
    maxWidth: "88%",
    padding: "9px 12px",
    borderRadius: "10px",
    fontSize: "13px",
    lineHeight: "1.4",
    whiteSpace: "pre-wrap",
  },
  availRow: { display: "flex", flexWrap: "wrap", gap: "6px", marginTop: "4px" },
  availChip: { fontSize: "11px", padding: "4px 8px", borderRadius: "6px", border: "1px solid #cbd5e1" },
  confirmCard: {
    background: "#ecfdf5",
    border: "1px solid #10b981",
    borderRadius: "8px",
    padding: "10px",
  },
  confirmBtn: {
    width: "100%",
    background: "#fb792b",
    color: "#fff",
    border: "none",
    padding: "8px 12px",
    borderRadius: "6px",
    fontWeight: "bold",
    cursor: "pointer",
    fontSize: "13px",
  },
  inputRow: {
    display: "flex",
    gap: "8px",
    padding: "10px",
    borderTop: "1px solid #e2e8f0",
    background: "#fff",
  },
  textarea: {
    flex: 1,
    padding: "8px",
    borderRadius: "6px",
    border: "1px solid #cbd5e1",
    fontSize: "12px",
    resize: "none",
    fontFamily: "inherit",
  },
  sendBtn: {
    background: "#213d77",
    color: "#fff",
    border: "none",
    borderRadius: "6px",
    padding: "0 14px",
    fontWeight: "bold",
    cursor: "pointer",
  },
};
