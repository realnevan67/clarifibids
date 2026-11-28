import type { FormEvent } from "react";
import { AlertTriangle, BookOpen, FileCheck, ShieldCheck } from "lucide-react";
import { PortalBanner } from "./PortalBanner";

interface SignInPageProps {
  creatingAccount: boolean;
  username: string;
  email: string;
  password: string;
  authError: string;
  authSubmitting: boolean;
  setUsername: (value: string) => void;
  setEmail: (value: string) => void;
  setPassword: (value: string) => void;
  handleLogin: (event: FormEvent) => void;
  toggleAccountMode: () => void;
}

export function SignInPage({
  creatingAccount,
  username,
  email,
  password,
  authError,
  authSubmitting,
  setUsername,
  setEmail,
  setPassword,
  handleLogin,
  toggleAccountMode,
}: SignInPageProps) {
  return (
    <div
      style={{
        display: "flex",
        flexDirection: "column",
        minHeight: "100vh",
        background: "#f8fafc",
      }}
    >
      <PortalBanner subtitle="Central Public Procurement Portal (CPPP)" />

      <div className="auth-page-wrapper" style={{ flex: 1 }}>
        {/* Left Side: Domain & Branding */}
        <div className="auth-brand-side">
          <div>
            <div className="brand-header-area">
              <div
                className="brand-large-icon"
                style={{ background: "#ffffff", border: "2px solid #ff9933" }}
              >
                <ShieldCheck size={36} color="#0a2540" />
              </div>
              <div>
                <div
                  style={{
                    fontSize: "0.78rem",
                    color: "#fef08a",
                    textTransform: "uppercase",
                    letterSpacing: "0.08em",
                    fontWeight: 700,
                  }}
                >
                  e-Procurement Portal (GePNIC)
                </div>
                <h1 className="brand-title" style={{ fontSize: "2.2rem" }}>
                  CLARIFIBIDS
                </h1>
                <p className="brand-subtitle" style={{ color: "#bae6fd" }}>
                  Instant, Grounded Assistance for GePNIC e-Tendering & Bidding
                </p>
              </div>
            </div>

            <div className="brand-feature-list">
              <div className="feature-item">
                <div
                  className="feature-icon-badge"
                  style={{
                    background: "rgba(239, 68, 68, 0.2)",
                    color: "#fca5a5",
                  }}
                >
                  <AlertTriangle size={22} />
                </div>
                <div>
                  <div className="feature-title">
                    Eliminate Technical Bid Rejections
                  </div>
                  <div className="feature-desc">
                    Solve critical blockers before tender deadlines—get instant,
                    step-by-step guidance on{" "}
                    <strong>DSC token recognition</strong>,{" "}
                    <strong>Java JRE 32/64-bit errors</strong>,{" "}
                    <strong>browser compatibility</strong>, and{" "}
                    <strong>BoQ template validation</strong>.
                  </div>
                </div>
              </div>

              <div className="feature-item">
                <div
                  className="feature-icon-badge"
                  style={{
                    background: "rgba(2, 132, 199, 0.2)",
                    color: "#7dd3fc",
                  }}
                >
                  <BookOpen size={22} />
                </div>
                <div>
                  <div className="feature-title">
                    Official Page-by-Page Document Citations
                  </div>
                  <div className="feature-desc">
                    Answers use excerpts from the indexed manuals. Open a
                    citation to check the original wording.
                  </div>
                </div>
              </div>

              <div className="feature-item">
                <div
                  className="feature-icon-badge"
                  style={{
                    background: "rgba(19, 136, 8, 0.2)",
                    color: "#86efac",
                  }}
                >
                  <FileCheck size={22} />
                </div>
                <div>
                  <div className="feature-title">
                    Role-Specific Procurement Guidance
                  </div>
                  <div className="feature-desc">
                    Personalized workflows for <strong>Domestic Bidders</strong>{" "}
                    (EMD exemption & vendor enrollment),{" "}
                    <strong>Foreign Bidders</strong> (overseas DSC & forex
                    currencies), and <strong>Department Users</strong> (tender
                    publishing & bid openers).
                  </div>
                </div>
              </div>
            </div>
          </div>

          <div className="brand-footer-note">
            Empowering government suppliers and procurement officers with fast,
            authoritative answers. Tender deadlines operate on Indian Standard
            Time (IST, GMT+5:30).
          </div>
        </div>

        {/* Right Side: Authentication Gateway Card */}
        <div className="auth-form-side">
          <div className="auth-form-container">
            <h2 className="auth-title">
              {creatingAccount
                ? "Create bidder account"
                : "Sign in to ClarifiBids"}
            </h2>
            {authError && (
              <div className="auth-error" role="alert">
                {authError}
              </div>
            )}
            <form
              onSubmit={handleLogin}
              style={{ display: "grid", gap: "0.9rem" }}
            >
              <label>
                Username
                <input
                  className="form-input"
                  value={username}
                  onChange={(e) => setUsername(e.target.value)}
                  autoComplete="username"
                  required
                  minLength={3}
                  maxLength={50}
                />
              </label>
              {creatingAccount && (
                <label>
                  Email
                  <input
                    className="form-input"
                    type="email"
                    value={email}
                    onChange={(e) => setEmail(e.target.value)}
                    autoComplete="email"
                    required
                    maxLength={100}
                  />
                </label>
              )}
              <label>
                Password
                <input
                  className="form-input"
                  type="password"
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  autoComplete={
                    creatingAccount ? "new-password" : "current-password"
                  }
                  required
                  minLength={creatingAccount ? 12 : 1}
                  maxLength={128}
                />
              </label>
              <button
                type="submit"
                className="submit-auth-btn"
                disabled={authSubmitting}
              >
                {authSubmitting
                  ? "Please wait…"
                  : creatingAccount
                    ? "Create account"
                    : "Sign in"}
              </button>
              <button
                type="button"
                className="pill-btn"
                onClick={toggleAccountMode}
              >
                {creatingAccount
                  ? "Already have an account?"
                  : "Create a bidder account"}
              </button>
            </form>
          </div>
        </div>
      </div>
    </div>
  );
}
