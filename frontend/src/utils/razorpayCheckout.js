import axiosClient from "../api/axiosClient";

export function loadRazorpayScript() {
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
    script.onload = () => resolve(Boolean(window.Razorpay));
    script.onerror = () => resolve(false);
    document.body.appendChild(script);
  });
}

/**
 * Shared 2-step Razorpay Test Mode flow:
 * 1. Create order on FastAPI (/api/payments/razorpay/order)
 * 2. Open Checkout.js and verify HMAC-SHA256 signature (/api/payments/razorpay/verify)
 */
export async function launchRazorpayPayment({
  pnr,
  description,
  user,
  onSuccess,
  onError,
  onDismiss,
}) {
  const sdkLoaded = await loadRazorpayScript();
  if (!sdkLoaded) {
    onError?.("Failed to load Razorpay Checkout SDK. Check internet connection or use Simulated Dev Mode.");
    return;
  }

  const { data: order } = await axiosClient.post("/payments/razorpay/order", { pnr });

  const rzp = new window.Razorpay({
    key: order.key_id,
    amount: order.amount,
    currency: order.currency,
    name: "IRCTC Railway Portal (Test Mode)",
    description: description || `PNR ${pnr}`,
    order_id: order.order_id,
    prefill: {
      name: user?.full_name || "",
      email: user?.email || "",
    },
    theme: { color: "#213d77" },
    modal: {
      ondismiss: () => onDismiss?.(),
    },
    handler: async (rzpResponse) => {
      try {
        const { data: verified } = await axiosClient.post("/payments/razorpay/verify", {
          pnr,
          razorpay_order_id: rzpResponse.razorpay_order_id,
          razorpay_payment_id: rzpResponse.razorpay_payment_id,
          razorpay_signature: rzpResponse.razorpay_signature,
        });
        onSuccess?.(verified);
      } catch (verifyErr) {
        onError?.(verifyErr.response?.data?.detail || "Payment signature verification failed");
      }
    },
  });

  rzp.on("payment.failed", (resp) => {
    onError?.(resp?.error?.description || "Razorpay payment failed");
  });
  rzp.open();
}
