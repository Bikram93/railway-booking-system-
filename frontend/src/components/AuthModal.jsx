import { useState } from "react";
import { useAuth } from "../context/AuthContext";

export default function AuthModal() {
  const { isAuthModalOpen, closeAuthModal, login, register } = useAuth();
  const [isLoginMode, setIsLoginMode] = useState(true);
  const [form, setForm] = useState({ full_name: "", email: "", password: "" });
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  if (!isAuthModalOpen) return null;

  const handleSubmit = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      if (isLoginMode) {
        await login(form.email, form.password);
      } else {
        await register(form.full_name, form.email, form.password);
      }
      setForm({ full_name: "", email: "", password: "" });
    } catch (err) {
      setError(err.response?.data?.detail || "Authentication failed");
    } finally {
      setLoading(false);
    }
  };

  return (
    <div style={styles.overlay}>
      <div style={styles.modal}>
        <div style={styles.header}>
          <h3>{isLoginMode ? "IRCTC Passenger Login" : "Create Account"}</h3>
          <button onClick={closeAuthModal} style={styles.closeBtn}>✕</button>
        </div>

        {error && <div style={styles.error}>{error}</div>}

        <form onSubmit={handleSubmit} style={styles.form}>
          {!isLoginMode && (
            <input
              type="text"
              placeholder="Full Name"
              required
              value={form.full_name}
              onChange={(e) => setForm({ ...form, full_name: e.target.value })}
              style={styles.input}
            />
          )}
          <input
            type="email"
            placeholder="Email Address"
            required
            value={form.email}
            onChange={(e) => setForm({ ...form, email: e.target.value })}
            style={styles.input}
          />
          <input
            type="password"
            placeholder="Password (min 6 chars)"
            required
            minLength={6}
            value={form.password}
            onChange={(e) => setForm({ ...form, password: e.target.value })}
            style={styles.input}
          />
          <button type="submit" disabled={loading} style={styles.submitBtn}>
            {loading ? "Please wait..." : isLoginMode ? "Login" : "Register"}
          </button>
        </form>

        <p style={styles.toggleText}>
          {isLoginMode ? "Don't have an account? " : "Already registered? "}
          <span
            onClick={() => {
              setIsLoginMode(!isLoginMode);
              setError("");
            }}
            style={styles.link}
          >
            {isLoginMode ? "Register Now" : "Sign In"}
          </span>
        </p>
      </div>
    </div>
  );
}

const styles = {
  overlay: {
    position: "fixed", inset: 0, backgroundColor: "rgba(0,0,0,0.55)",
    display: "flex", alignItems: "center", justifyContent: "center", zIndex: 1000,
  },
  modal: {
    background: "#fff", padding: "24px", borderRadius: "8px", width: "360px",
    boxShadow: "0 10px 25px rgba(0,0,0,0.2)",
  },
  header: { display: "flex", justifyContent: "space-between", alignItems: "center", marginBottom: "16px" },
  closeBtn: { background: "none", border: "none", fontSize: "18px", cursor: "pointer" },
  form: { display: "flex", flexDirection: "column", gap: "12px" },
  input: { padding: "10px", borderRadius: "4px", border: "1px solid #ccc", fontSize: "14px" },
  submitBtn: {
    padding: "10px", background: "#fb792b", color: "#fff", border: "none",
    borderRadius: "4px", fontWeight: "bold", cursor: "pointer",
  },
  error: { background: "#ffe5e5", color: "#c00", padding: "8px", borderRadius: "4px", marginBottom: "12px", fontSize: "13px" },
  toggleText: { marginTop: "14px", fontSize: "13px", textAlign: "center" },
  link: { color: "#0056b3", fontWeight: "bold", cursor: "pointer" },
};
