import { useState, useEffect } from "react";
import axiosClient from "../api/axiosClient";
import { useAuth } from "../context/AuthContext";
import { launchRazorpayPayment } from "../utils/razorpayCheckout";

const SAMPLE_PROMPT = "Book tomorrow's 12951 for me and my wife";

export default function AiBookingAssistant({ onPaymentReady, onBookingConfirmed }) {
  const { user, openAuthModal } = useAuth();
  const [open, setOpen] = useState(false);
  const [showProfiles, setShowProfiles] = useState(false);
  const [savedProfiles, setSavedProfiles] = useState([]);
  const [newProfile, setNewProfile] = useState({
    label: "father",
    name: "",
    age: "",
    gender: "M",
    default_berth_preference: "LB",
  });
  const [input, setInput] = useState("");
  const [messages, setMessages] = useState([
    {
      role: "assistant",
      content:
        "Hi! Try 'Book tomorrow's 12951 for me and my wife' or enter passenger details / paste CSV — I'll check live availability, lock seats, and launch Razorpay checkout.",
    },
  ]);
  const [pendingItinerary, setPendingItinerary] = useState(null);
  const [lastAvailability, setLastAvailability] = useState(null);
  const [loading, setLoading] = useState(false);

  const loadSavedProfiles = async () => {
    if (!user) return;
    try {
      const { data } = await axiosClient.get("/passengers/saved");
      setSavedProfiles(data);
    } catch {
      setSavedProfiles([]);
    }
  };

  useEffect(() => {
    if (open && user) {
      loadSavedProfiles();
    }
  }, [open, user]);

  const handleSaveProfile = async (e) => {
    e.preventDefault();
    if (!user) {
      openAuthModal();
      return;
    }
    try {
      await axiosClient.post("/passengers/saved", {
        ...newProfile,
        age: Number(newProfile.age),
        default_berth_preference: newProfile.default_berth_preference || null,
      });
      setNewProfile({ label: "", name: "", age: "", gender: "M", default_berth_preference: "LB" });
      loadSavedProfiles();
    } catch (err) {
      alert(err.response?.data?.detail || "Could not save passenger profile");
    }
  };

  const handleDeleteProfile = async (id) => {
    await axiosClient.delete(`/passengers/saved/${id}`);
    loadSavedProfiles();
  };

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
              ✨ Sample ("me & wife")
            </button>
            <button
              type="button"
              onClick={() => setShowProfiles((v) => !v)}
              style={styles.uploadLabel}
            >
              👥 Saved ({savedProfiles.length})
            </button>
            <label style={styles.uploadLabel}>
              📄 CSV
              <input type="file" accept=".txt,.csv" onChange={handleFileUpload} style={{ display: "none" }} />
            </label>
          </div>

          {showProfiles && (
            <div style={styles.profileDrawer}>
              <div style={{ fontSize: "11px", fontWeight: "bold", marginBottom: "6px", color: "#213d77" }}>
                Saved Passenger Profiles (use aliases like "me", "wife", "father" in chat):
              </div>
              {savedProfiles.map((p) => (
                <div key={p.id} style={styles.profileRow}>
                  <span>
                    <strong>{p.label}</strong>: {p.name} ({p.age}/{p.gender}{p.default_berth_preference ? `, ${p.default_berth_preference}` : ""})
                  </span>
                  <button type="button" onClick={() => handleDeleteProfile(p.id)} style={styles.delProfBtn}>
                    ✕
                  </button>
                </div>
              ))}
              <form onSubmit={handleSaveProfile} style={styles.profileForm}>
                <input
                  placeholder="label (wife)"
                  required
                  value={newProfile.label}
                  onChange={(e) => setNewProfile({ ...newProfile, label: e.target.value })}
                  style={{ ...styles.profInput, width: "68px" }}
                />
                <input
                  placeholder="Full Name"
                  required
                  value={newProfile.name}
                  onChange={(e) => setNewProfile({ ...newProfile, name: e.target.value })}
                  style={{ ...styles.profInput, flex: 1 }}
                />
                <input
                  type="number"
                  placeholder="Age"
                  min={1}
                  max={120}
                  required
                  value={newProfile.age}
                  onChange={(e) => setNewProfile({ ...newProfile, age: e.target.value })}
                  style={{ ...styles.profInput, width: "44px" }}
                />
                <select
                  value={newProfile.gender}
                  onChange={(e) => setNewProfile({ ...newProfile, gender: e.target.value })}
                  style={styles.profInput}
                >
                  <option value="M">M</option>
                  <option value="F">F</option>
                  <option value="O">O</option>
                </select>
                <button type="submit" style={styles.saveProfBtn}>Save</button>
              </form>
            </div>
          )}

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
  profileDrawer: {
    background: "#f8fafc",
    borderBottom: "1px solid #e2e8f0",
    padding: "8px 10px",
    maxHeight: "170px",
    overflowY: "auto",
  },
  profileRow: {
    display: "flex",
    justifyContent: "space-between",
    alignItems: "center",
    fontSize: "11px",
    background: "#fff",
    padding: "4px 6px",
    borderRadius: "4px",
    border: "1px solid #e2e8f0",
    marginBottom: "4px",
  },
  delProfBtn: { background: "none", border: "none", color: "#dc2626", cursor: "pointer", fontSize: "11px" },
  profileForm: { display: "flex", gap: "4px", marginTop: "6px" },
  profInput: { padding: "4px 6px", fontSize: "11px", border: "1px solid #cbd5e1", borderRadius: "4px" },
  saveProfBtn: {
    background: "#213d77",
    color: "#fff",
    border: "none",
    borderRadius: "4px",
    padding: "4px 8px",
    fontSize: "11px",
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
