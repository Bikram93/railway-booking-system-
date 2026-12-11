import { useState, useEffect } from "react";
import { AuthProvider, useAuth } from "./context/AuthContext";
import AuthModal from "./components/AuthModal";
import CheckoutModal from "./components/CheckoutModal";
import PnrEnquiryWidget from "./components/PnrEnquiryWidget";
import TrainSearchPage from "./components/TrainSearchPage";
import MyBookingsPage from "./pages/MyBookingsPage";
import AdminDashboard from "./pages/AdminDashboard";

function Navbar({ activeTab, setActiveTab }) {
  const { user, isAdmin, openAuthModal, logout } = useAuth();

  const tabStyle = (tab) => ({
    padding: "6px 12px",
    borderRadius: "4px",
    border: "none",
    cursor: "pointer",
    fontWeight: activeTab === tab ? "bold" : "normal",
    background: activeTab === tab ? "#fb792b" : "rgba(255,255,255,0.12)",
    color: "#fff",
  });

  return (
    <nav style={{ background: "#213d77", color: "#fff", padding: "12px 24px", display: "flex", justifyContent: "space-between", alignItems: "center", flexWrap: "wrap", gap: "12px" }}>
      <div style={{ display: "flex", gap: "12px", alignItems: "center" }}>
        <strong
          onClick={() => setActiveTab("SEARCH")}
          style={{ fontSize: "18px", cursor: "pointer", marginRight: "8px" }}
        >
          🚆 IRCTC Clone
        </strong>
        <button onClick={() => setActiveTab("SEARCH")} style={tabStyle("SEARCH")}>
          Search & PNR
        </button>
        {user && (
          <button onClick={() => setActiveTab("MY_BOOKINGS")} style={tabStyle("MY_BOOKINGS")}>
            My Bookings
          </button>
        )}
        {isAdmin && (
          <button onClick={() => setActiveTab("ADMIN")} style={tabStyle("ADMIN")}>
            Admin Panel
          </button>
        )}
      </div>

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

function MainContent() {
  const { user, isAdmin } = useAuth();
  const [activeTab, setActiveTab] = useState("SEARCH");
  const [selectedBooking, setSelectedBooking] = useState(null);

  useEffect(() => {
    if (!user && activeTab !== "SEARCH") {
      setActiveTab("SEARCH");
    } else if (activeTab === "ADMIN" && !isAdmin) {
      setActiveTab("SEARCH");
    }
  }, [user, isAdmin, activeTab]);

  return (
    <>
      <Navbar activeTab={activeTab} setActiveTab={setActiveTab} />
      {activeTab === "SEARCH" && (
        <>
          <div style={{ maxWidth: "960px", margin: "20px auto 0", padding: "0 16px" }}>
            <PnrEnquiryWidget />
          </div>
          <TrainSearchPage onSelectBooking={setSelectedBooking} />
        </>
      )}
      {activeTab === "MY_BOOKINGS" && user && <MyBookingsPage />}
      {activeTab === "ADMIN" && isAdmin && <AdminDashboard />}
      <CheckoutModal
        selection={selectedBooking}
        onClose={() => setSelectedBooking(null)}
      />
      <AuthModal />
    </>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <MainContent />
    </AuthProvider>
  );
}
