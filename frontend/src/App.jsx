import { useState, useEffect } from "react";
import { AuthProvider, useAuth } from "./context/AuthContext";
import AuthModal from "./components/AuthModal";
import TrainSearchPage from "./components/TrainSearchPage";
import PnrEnquiryWidget from "./components/PnrEnquiryWidget";
import CheckoutModal from "./components/CheckoutModal";
import AiBookingAssistant from "./components/AiBookingAssistant";
import MyBookingsPage from "./pages/MyBookingsPage";
import AdminDashboard from "./pages/AdminDashboard";

function MainApp() {
  const { user, isAdmin, openAuthModal, logout } = useAuth();
  const [activeTab, setActiveTab] = useState("SEARCH"); // SEARCH | MY_BOOKINGS | ADMIN
  const [bookingSelection, setBookingSelection] = useState(null);
  const [prelockedData, setPrelockedData] = useState(null);

  useEffect(() => {
    if (!user && activeTab !== "SEARCH") {
      setActiveTab("SEARCH");
    } else if (activeTab === "ADMIN" && !isAdmin) {
      setActiveTab("SEARCH");
    }
  }, [user, isAdmin, activeTab]);

  return (
    <div style={{ minHeight: "100vh", background: "#f4f6f9", fontFamily: "system-ui, sans-serif" }}>
      <nav style={styles.navbar}>
        <div style={{ display: "flex", alignItems: "center", gap: "20px" }}>
          <strong style={{ fontSize: "19px", cursor: "pointer" }} onClick={() => setActiveTab("SEARCH")}>
            🚆 IRCTC Railway Portal
          </strong>
          <button onClick={() => setActiveTab("SEARCH")} style={styles.navLink}>Book Trains</button>
          {user && (
            <button onClick={() => setActiveTab("MY_BOOKINGS")} style={styles.navLink}>
              My Bookings
            </button>
          )}
          {isAdmin && (
            <button onClick={() => setActiveTab("ADMIN")} style={styles.navLink}>
              Admin Panel
            </button>
          )}
        </div>

        <div>
          {user ? (
            <div style={{ display: "flex", gap: "12px", alignItems: "center" }}>
              <span style={{ fontSize: "14px" }}>👤 {user.full_name}</span>
              <button onClick={logout} style={styles.logoutBtn}>Logout</button>
            </div>
          ) : (
            <button onClick={openAuthModal} style={styles.loginBtn}>Login / Register</button>
          )}
        </div>
      </nav>

      {activeTab === "SEARCH" && (
        <>
          <div style={{ maxWidth: "960px", margin: "20px auto 0", padding: "0 16px" }}>
            <PnrEnquiryWidget />
          </div>
          <TrainSearchPage onSelectBooking={(sel) => setBookingSelection(sel)} />
        </>
      )}

      {activeTab === "MY_BOOKINGS" && user && <MyBookingsPage />}
      {activeTab === "ADMIN" && isAdmin && <AdminDashboard />}

      <CheckoutModal
        selection={bookingSelection}
        prelockedData={prelockedData}
        onClose={() => {
          setBookingSelection(null);
          setPrelockedData(null);
        }}
      />
      <AiBookingAssistant
        onPaymentReady={(booking, trainSummary) =>
          setPrelockedData({ booking, trainSummary, initialStep: "PAYMENT" })
        }
        onBookingConfirmed={(booking, trainSummary) =>
          setPrelockedData({ booking, trainSummary, initialStep: "RECEIPT" })
        }
      />
      <AuthModal />
    </div>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <MainApp />
    </AuthProvider>
  );
}

const styles = {
  navbar: {
    background: "#213d77", color: "#fff", padding: "12px 24px",
    display: "flex", justifyContent: "space-between", alignItems: "center",
  },
  navLink: {
    background: "none", border: "none", color: "#e2e8f0",
    fontSize: "14px", fontWeight: "bold", cursor: "pointer",
  },
  loginBtn: {
    background: "#fb792b", color: "#fff", border: "none",
    padding: "7px 14px", borderRadius: "5px", fontWeight: "bold", cursor: "pointer",
  },
  logoutBtn: {
    background: "#fff", color: "#213d77", border: "none",
    padding: "6px 12px", borderRadius: "5px", fontWeight: "bold", cursor: "pointer",
  },
};
