import { AuthProvider, useAuth } from "./context/AuthContext";
import AuthModal from "./components/AuthModal";
import TrainSearchPage from "./components/TrainSearchPage";

function Navbar() {
  const { user, openAuthModal, logout } = useAuth();
  return (
    <nav style={{ background: "#213d77", color: "#fff", padding: "12px 24px", display: "flex", justifyContent: "space-between", alignItems: "center" }}>
      <strong style={{ fontSize: "18px" }}>🚆 IRCTC Clone</strong>
      {user ? (
        <div style={{ display: "flex", gap: "12px", alignItems: "center" }}>
          <span>Hi, {user.full_name}</span>
          <button onClick={logout} style={{ padding: "6px 12px", cursor: "pointer" }}>Logout</button>
        </div>
      ) : (
        <button onClick={openAuthModal} style={{ padding: "6px 14px", background: "#fb792b", color: "#fff", border: "none", borderRadius: "4px", cursor: "pointer", fontWeight: "bold" }}>
          Login / Register
        </button>
      )}
    </nav>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <Navbar />
      <AuthModal />
      <TrainSearchPage
        onSelectBooking={(selection) =>
          alert(`Selected ${selection.train.train_name} (${selection.selectedClass.coach_class}) - Ready for Chunk 4 Booking!`)
        }
      />
    </AuthProvider>
  );
}
