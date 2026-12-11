import { useState, useEffect } from "react";
import axiosClient from "../api/axiosClient";
import { useAuth } from "../context/AuthContext";

function loadRazorpayScript() {
  if (window.Razorpay) return Promise.resolve(true);
  return new Promise((resolve) => {
    const existing = document.querySelector('script[src="https://checkout.razorpay.com/v1/checkout.js"]');
    if (existing) {
      existing.addEventListener("load", () => resolve(Boolean(window.Razorpay)));
      existing.addEventListener("error", () => resolve(false));
      return;
    }
    const script = document.createElement("script");
    script.src = "https://checkout.razorpay.com/v1/checkout.js";
    script.async = true;
    script.onload = () => resolve(true);
    script.onerror = () => resolve(false);
    document.body.appendChild(script);
  });
}

export default function CheckoutModal({ selection, onClose }) {
  const { user, openAuthModal } = useAuth();
  const [step, setStep] = useState("PASSENGERS"); // PASSENGERS -> PAYMENT -> RECEIPT
  const [passengers, setPassengers] = useState([
    { name: "", age: "", gender: "M", berth_preference: "LB" },
  ]);
  const [booking, setBooking] = useState(null);
  const [secondsLeft, setSecondsLeft] = useState(300);
  const [paymentMethod, setPaymentMethod] = useState("RAZORPAY_TEST");
  const [razorpayConfigured, setRazorpayConfigured] = useState(null);
  const [upiId, setUpiId] = useState("rahul@okicici");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setStep("PASSENGERS");
    setPassengers([{ name: "", age: "", gender: "M", berth_preference: "LB" }]);
    setBooking(null);
    setSecondsLeft(300);
    setPaymentMethod("RAZORPAY_TEST");
    setError("");
  }, [selection]);

  useEffect(() => {
    if (step !== "PAYMENT") return;
    axiosClient
      .get("/payments/razorpay/config")
      .then(({ data }) => setRazorpayConfigured(Boolean(data?.configured)))
      .catch(() => setRazorpayConfigured(false));

    const timer = setInterval(() => {
      setSecondsLeft((prev) => (prev > 0 ? prev - 1 : 0));
    }, 1000);
    return () => clearInterval(timer);
  }, [step]);

  if (!selection) return null;
  const { train, selectedClass, travelDate } = selection;

  const addPassenger = () => {
    if (passengers.length < 6) {
      setPassengers([...passengers, { name: "", age: "", gender: "M", berth_preference: "LB" }]);
    }
  };

  const removePassenger = (index) => {
    if (passengers.length > 1) {
      setPassengers(passengers.filter((_, i) => i !== index));
    }
  };

  const updatePassenger = (idx, field, value) => {
    setPassengers((prev) =>
      prev.map((p, i) => (i === idx ? { ...p, [field]: value } : p))
    );
  };

  // Step 1: Lock seats atomically for 5 minutes
  const handleProceedToPay = async (e) => {
    e.preventDefault();
    if (!user) {
      openAuthModal();
      return;
    }
    setLoading(true);
    setError("");
    try {
      const { data } = await axiosClient.post("/bookings/lock", {
        train_id: train.train_id,
        travel_date: travelDate,
        source_code: train.source_code,
        dest_code: train.dest_code,
        coach_class: selectedClass.coach_class,
        passengers: passengers.map((p) => ({
          ...p,
          age: Number(p.age),
          berth_preference: p.berth_preference || null,
        })),
      });
      setBooking(data);
      setSecondsLeft(300);
      setStep("PAYMENT");
    } catch (err) {
      setError(err.response?.data?.detail || "Could not lock seats");
    } finally {
      setLoading(false);
    }
  };

  // Step 2A: Strict 2-step Razorpay Test Mode verification flow
  const handleRazorpayCheckout = async () => {
    setLoading(true);
    setError("");
    try {
      const sdkLoaded = await loadRazorpayScript();
      if (!sdkLoaded) {
        setError("Failed to load Razorpay Checkout SDK. Check internet connection or use Simulated Dev Mode.");
        setLoading(false);
        return;
      }

      // 2-Step Step 1: Create authenticated Razorpay order on backend
      const { data: order } = await axiosClient.post("/payments/razorpay/order", {
        pnr: booking.pnr,
      });

      const rzp = new window.Razorpay({
        key: order.key_id,
        amount: order.amount,
        currency: order.currency,
        name: "IRCTC Railway Portal (Test Mode)",
        description: `PNR ${booking.pnr} • ${train.train_number} ${train.train_name}`,
        order_id: order.order_id,
        prefill: {
          name: user?.full_name || "",
          email: user?.email || "",
        },
        theme: { color: "#213d77" },
        modal: {
          ondismiss: () => setLoading(false),
        },
        // 2-Step Step 2: Cryptographically verify HMAC-SHA256 signature on backend
        handler: async (rzpResponse) => {
          try {
            const { data: verified } = await axiosClient.post("/payments/razorpay/verify", {
              pnr: booking.pnr,
              razorpay_order_id: rzpResponse.razorpay_order_id,
              razorpay_payment_id: rzpResponse.razorpay_payment_id,
              razorpay_signature: rzpResponse.razorpay_signature,
            });
            setBooking(verified);
            setStep("RECEIPT");
          } catch (verifyErr) {
            setError(verifyErr.response?.data?.detail || "Payment signature verification failed");
          } finally {
            setLoading(false);
          }
        },
      });

      rzp.on("payment.failed", (resp) => {
        setError(resp?.error?.description || "Razorpay payment failed");
        setLoading(false);
      });
      rzp.open();
    } catch (err) {
      setError(err.response?.data?.detail || "Could not initiate Razorpay Test Mode checkout");
      setLoading(false);
    }
  };

  // Step 2B: Complete payment (Razorpay 2-step or simulated local dev fallback)
  const handleCompletePayment = async (e) => {
    e.preventDefault();
    if (paymentMethod === "RAZORPAY_TEST") {
      await handleRazorpayCheckout();
      return;
    }

    setLoading(true);
    setError("");
    try {
      const mockTxnRef = `TXN${Date.now()}`;
      const { data } = await axiosClient.post(
        `/bookings/${booking.pnr}/payment-callback`,
        {
          payment_method: paymentMethod,
          transaction_ref: mockTxnRef,
        }
      );
      setBooking(data);
      setStep("RECEIPT");
    } catch (err) {
      setError(err.response?.data?.detail || "Payment failed");
    } finally {
      setLoading(false);
    }
  };

  const mins = String(Math.floor(secondsLeft / 60)).padStart(2, "0");
  const secs = String(secondsLeft % 60).padStart(2, "0");

  return (
    <div style={styles.overlay}>
      <div style={styles.modal}>
        <div style={styles.header}>
          <h3 style={{ margin: 0 }}>
            {step === "PASSENGERS" && "1. Passenger Details"}
            {step === "PAYMENT" && "2. IRCTC / Razorpay Test Checkout"}
            {step === "RECEIPT" && "✅ E-Ticket Confirmed"}
          </h3>
          <button onClick={onClose} style={styles.closeBtn}>✕</button>
        </div>

        <div style={styles.summaryBar}>
          <strong>{train.train_number} {train.train_name}</strong> ({selectedClass.coach_class}) •{" "}
          {train.source_code} → {train.dest_code} • {travelDate}
        </div>

        {error && <div style={styles.error}>{error}</div>}

        {/* STEP 1: PASSENGER FORM */}
        {step === "PASSENGERS" && (
          <form onSubmit={handleProceedToPay}>
            {passengers.map((pax, idx) => (
              <div key={idx} style={styles.paxRow}>
                <input
                  type="text"
                  placeholder={`Passenger ${idx + 1} Full Name`}
                  minLength={2}
                  maxLength={100}
                  required
                  value={pax.name}
                  onChange={(e) => updatePassenger(idx, "name", e.target.value)}
                  style={{ ...styles.input, flex: 2 }}
                />
                <input
                  type="number"
                  placeholder="Age"
                  min={1}
                  max={120}
                  required
                  value={pax.age}
                  onChange={(e) => updatePassenger(idx, "age", e.target.value)}
                  style={{ ...styles.input, width: "62px" }}
                />
                <select
                  value={pax.gender}
                  onChange={(e) => updatePassenger(idx, "gender", e.target.value)}
                  style={styles.input}
                >
                  <option value="M">M</option>
                  <option value="F">F</option>
                  <option value="O">O</option>
                </select>
                <select
                  value={pax.berth_preference}
                  onChange={(e) => updatePassenger(idx, "berth_preference", e.target.value)}
                  style={styles.input}
                >
                  <option value="">No Pref</option>
                  <option value="LB">Lower (LB)</option>
                  <option value="MB">Middle (MB)</option>
                  <option value="UB">Upper (UB)</option>
                  <option value="SL">Side Lower (SL)</option>
                  <option value="SU">Side Upper (SU)</option>
                </select>
                {passengers.length > 1 && (
                  <button type="button" onClick={() => removePassenger(idx)} style={styles.delBtn}>
                    🗑
                  </button>
                )}
              </div>
            ))}

            {passengers.length < 6 && (
              <button type="button" onClick={addPassenger} style={styles.addBtn}>
                + Add Passenger
              </button>
            )}

            <div style={styles.footer}>
              <div>
                <div style={{ fontSize: "12px", color: "#666" }}>Total Ticket Fare</div>
                <strong style={{ fontSize: "18px" }}>₹{selectedClass.fare * passengers.length}</strong>
              </div>
              <button type="submit" disabled={loading} style={styles.orangeBtn}>
                {loading ? "Locking Berths..." : "Lock Seats & Pay →"}
              </button>
            </div>
          </form>
        )}

        {/* STEP 2: SIMULATED PAYMENT GATEWAY */}
        {step === "PAYMENT" && booking && (
          <form onSubmit={handleCompletePayment}>
            <div style={styles.lockAlert}>
              🔒 Berths locked for <strong>{mins}:{secs}</strong> | PNR: <strong>{booking.pnr}</strong>
            </div>

            <div style={{ marginBottom: "14px", fontSize: "13px" }}>
              <strong>Provisional Allocation:</strong>
              <ul style={{ margin: "6px 0", paddingLeft: "18px" }}>
                {booking.passengers.map((p) => (
                  <li key={p.id}>
                    {p.name} ({p.age}/{p.gender}) — <strong>{p.current_status}</strong> [{p.seat_lock_status}]
                  </li>
                ))}
              </ul>
            </div>

            <div style={styles.paymentBox}>
              <label style={styles.payTab}>
                <input
                  type="radio"
                  checked={paymentMethod === "RAZORPAY_TEST"}
                  onChange={() => setPaymentMethod("RAZORPAY_TEST")}
                />{" "}
                Razorpay Test Mode (2-Step HMAC Verified)
                {razorpayConfigured === false && (
                  <span style={{ fontSize: "11px", color: "#b45309", marginLeft: "6px" }}>
                    (Needs keys in backend/.env)
                  </span>
                )}
              </label>

              <label style={{ ...styles.payTab, marginTop: "10px" }}>
                <input
                  type="radio"
                  checked={paymentMethod === "UPI"}
                  onChange={() => setPaymentMethod("UPI")}
                />{" "}
                Simulated UPI (Local Dev Mode)
              </label>
              {paymentMethod === "UPI" && (
                <input
                  type="text"
                  value={upiId}
                  onChange={(e) => setUpiId(e.target.value)}
                  placeholder="Enter UPI ID (e.g. name@upi)"
                  required
                  style={{ ...styles.input, width: "100%", marginTop: "8px", boxSizing: "border-box" }}
                />
              )}

              <label style={{ ...styles.payTab, marginTop: "10px" }}>
                <input
                  type="radio"
                  checked={paymentMethod === "CARD"}
                  onChange={() => setPaymentMethod("CARD")}
                />{" "}
                Simulated Card (Local Dev Mode)
              </label>
            </div>

            <div style={styles.footer}>
              <strong style={{ fontSize: "18px" }}>Pay ₹{booking.total_fare}</strong>
              <button
                type="submit"
                disabled={loading || secondsLeft === 0}
                style={styles.greenBtn}
              >
                {loading ? "Verifying Payment..." : `Pay ₹${booking.total_fare} Now`}
              </button>
            </div>
          </form>
        )}

        {/* STEP 3: CONFIRMED E-TICKET RECEIPT */}
        {step === "RECEIPT" && booking && (
          <div>
            <div style={styles.receiptCard}>
              <div style={{ display: "flex", justifyContent: "space-between", marginBottom: "10px" }}>
                <span>PNR Number: <strong style={{ fontSize: "16px", color: "#213d77" }}>{booking.pnr}</strong></span>
                <span style={styles.statusBadge}>{booking.status}</span>
              </div>
              <div style={{ fontSize: "12px", color: "#555", marginBottom: "10px" }}>
                Payment Ref: {booking.payment_id} | Paid: ₹{booking.total_fare}
              </div>
              <table style={{ width: "100%", borderCollapse: "collapse", fontSize: "13px" }}>
                <thead>
                  <tr style={{ background: "#f1f5f9", textAlign: "left" }}>
                    <th style={{ padding: "6px 8px" }}>Passenger</th>
                    <th style={{ padding: "6px 8px" }}>Age/Sex</th>
                    <th style={{ padding: "6px 8px" }}>Booking Status</th>
                  </tr>
                </thead>
                <tbody>
                  {booking.passengers.map((p) => (
                    <tr key={p.id} style={{ borderTop: "1px solid #e2e8f0" }}>
                      <td style={{ padding: "6px 8px" }}>{p.name}</td>
                      <td style={{ padding: "6px 8px" }}>{p.age}/{p.gender}</td>
                      <td style={{ padding: "6px 8px", fontWeight: "bold" }}>{p.current_status}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <div style={{ textAlign: "right", marginTop: "14px" }}>
              <button type="button" onClick={onClose} style={styles.orangeBtn}>
                Done
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
const styles = {
overlay: {
position: "fixed", inset: 0, background: "rgba(0,0,0,0.6)",
display: "flex", alignItems: "center", justifyContent: "center", zIndex: 1000,
},
modal: { background: "#fff", padding: "24px", borderRadius: "10px", width: "560px", maxWidth: "95vw" },
header: { display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "10px" },
closeBtn: { background: "none", border: "none", fontSize: "18px", cursor: "pointer" },
summaryBar: { background: "#f0f4f8", padding: "10px 12px", borderRadius: "6px", fontSize: "13px", marginBottom: "14px" },
paxRow: { display: "flex", gap: "8px", marginBottom: "10px", alignItems: "center" },
input: { padding: "8px", borderRadius: "4px", border: "1px solid #ccc", fontSize: "13px" },
delBtn: { background: "none", border: "none", cursor: "pointer", fontSize: "15px" },
addBtn: { background: "#eef2f7", border: "1px dashed #213d77", color: "#213d77", padding: "6px 12px", borderRadius: "4px", cursor: "pointer", fontSize: "13px" },
footer: { display: "flex", justifyContent: "space-between", alignItems: "center", marginTop: "18px", borderTop: "1px solid #eee", paddingTop: "14px" },
orangeBtn: { background: "#fb792b", color: "#fff", border: "none", padding: "10px 18px", borderRadius: "6px", fontWeight: "bold", cursor: "pointer" },
greenBtn: { background: "#28a745", color: "#fff", border: "none", padding: "10px 18px", borderRadius: "6px", fontWeight: "bold", cursor: "pointer" },
lockAlert: { background: "#fff3cd", color: "#856404", padding: "10px", borderRadius: "6px", marginBottom: "12px", fontSize: "13px" },
paymentBox: { border: "1px solid #ddd", borderRadius: "8px", padding: "14px", background: "#fafafa" },
payTab: { display: "block", fontSize: "14px", fontWeight: "bold", cursor: "pointer" },
receiptCard: { border: "1px solid #cbd5e1", borderRadius: "8px", padding: "14px", background: "#f8fafc" },
statusBadge: { background: "#d4edda", color: "#155724", padding: "3px 10px", borderRadius: "12px", fontWeight: "bold", fontSize: "12px" },
error: { background: "#ffe5e5", color: "#c00", padding: "8px", borderRadius: "4px", marginBottom: "10px", fontSize: "13px" },
};


