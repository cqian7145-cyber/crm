package verifier

import (
	"net"
	"strings"
	"time"

	emailverifier "github.com/AfterShip/email-verifier"
)

const (
	StatusValid   = "VALID"
	StatusInvalid = "INVALID"
	StatusRisky   = "RISKY"
)

// Config controls SMTP probing and mock behavior for local development.
type Config struct {
	MockSMTPCheck bool
	HelloDomain   string
	FromAddress   string
	SMTPTimeout   time.Duration
}

// VerifyResponse matches the PostgreSQL `email_verifications` schema and API contract.
type VerifyResponse struct {
	Email           string   `json:"email"`
	SyntaxValid     bool     `json:"syntax_valid"`
	HasMXRecords    bool     `json:"has_mx_records"`
	MXRecords       []string `json:"mx_records"`
	IsDisposable    bool     `json:"is_disposable"`
	IsRoleAccount   bool     `json:"is_role_account"`
	IsCatchAll      bool     `json:"is_catch_all"`
	SMTPReachable   bool     `json:"smtp_reachable"`
	SMTPDeliverable bool     `json:"smtp_deliverable"`
	SMTPResponse    string   `json:"smtp_response"`
	Mocked          bool     `json:"mocked"`
	Status          string   `json:"status"`
}

// Service wraps AfterShip/email-verifier with strict B2B cold-email red-line rules.
type Service struct {
	cfg      Config
	verifier *emailverifier.Verifier
	mxLookup func(domain string) ([]string, error)
}

func NewService(cfg Config) *Service {
	if cfg.HelloDomain == "" {
		cfg.HelloDomain = "mail.example.com"
	}
	if cfg.FromAddress == "" {
		cfg.FromAddress = "verify@example.com"
	}
	if cfg.SMTPTimeout <= 0 {
		cfg.SMTPTimeout = 8 * time.Second
	}

	v := emailverifier.NewVerifier().
		EnableDomainSuggest().
		FromEmail(cfg.FromAddress).
		HelloName(cfg.HelloDomain).
		ConnectTimeout(cfg.SMTPTimeout).
		OperationTimeout(cfg.SMTPTimeout)

	if !cfg.MockSMTPCheck {
		v = v.EnableSMTPCheck().EnableCatchAllCheck()
	}

	return &Service{
		cfg:      cfg,
		verifier: v,
		mxLookup: defaultMXLookup,
	}
}

func defaultMXLookup(domain string) ([]string, error) {
	records, err := net.LookupMX(domain)
	if err != nil {
		return nil, err
	}
	out := make([]string, 0, len(records))
	for _, r := range records {
		out = append(out, strings.TrimSuffix(r.Host, "."))
	}
	return out, nil
}

func isReservedTestDomain(domain string) bool {
	d := strings.ToLower(domain)
	if d == "example.com" || d == "example.org" || d == "example.net" || d == "example.de" {
		return true
	}
	for _, suffix := range []string{".example.com", ".example.org", ".example.net", ".example.de", ".example.com.au", ".example.sg", ".test", ".local"} {
		if strings.HasSuffix(d, suffix) {
			return true
		}
	}
	return false
}

// Verify runs syntax, disposable, role-account, MX, and SMTP/mock checks.
func (s *Service) Verify(rawEmail string) VerifyResponse {
	email := strings.TrimSpace(strings.ToLower(rawEmail))
	resp := VerifyResponse{
		Email:     email,
		MXRecords: []string{},
		Mocked:    s.cfg.MockSMTPCheck,
		Status:    StatusInvalid,
	}

	syntax := s.verifier.ParseAddress(email)
	resp.SyntaxValid = syntax.Valid
	if !syntax.Valid {
		resp.SMTPResponse = "invalid email syntax"
		resp.Status = ClassifyStatus(resp)
		return resp
	}

	username := strings.ToLower(syntax.Username)
	domain := strings.ToLower(syntax.Domain)

	resp.IsDisposable = s.verifier.IsDisposable(domain)
	resp.IsRoleAccount = s.verifier.IsRoleAccount(username)

	if resp.IsDisposable {
		resp.SMTPResponse = "disposable email domain rejected"
		resp.Status = ClassifyStatus(resp)
		return resp
	}

	// Perform MX lookup (with RFC 2606 test-domain support in MOCK_SMTP_CHECK mode).
	mxs, err := s.mxLookup(domain)
	if err == nil && len(mxs) > 0 {
		resp.HasMXRecords = true
		resp.MXRecords = mxs
	} else if s.cfg.MockSMTPCheck && isReservedTestDomain(domain) {
		resp.HasMXRecords = true
		resp.MXRecords = []string{"mx1." + domain}
	} else {
		resp.HasMXRecords = false
		resp.SMTPResponse = "no MX records found"
		resp.Status = ClassifyStatus(resp)
		return resp
	}

	if s.cfg.MockSMTPCheck {
		s.applyMockSMTPCheck(username, domain, &resp)
		resp.Status = ClassifyStatus(resp)
		return resp
	}

	// Live SMTP + Catch-All handshake using AfterShip/email-verifier
	result, err := s.verifier.Verify(email)
	if err != nil || result == nil {
		resp.SMTPReachable = false
		resp.SMTPDeliverable = false
		if err != nil {
			resp.SMTPResponse = err.Error()
		} else {
			resp.SMTPResponse = "smtp verification returned empty result"
		}
		resp.Status = ClassifyStatus(resp)
		return resp
	}

	if result.SMTP != nil {
		resp.SMTPReachable = result.SMTP.HostExists
		resp.SMTPDeliverable = result.SMTP.Deliverable
		resp.IsCatchAll = result.SMTP.CatchAll
		if result.SMTP.CatchAll {
			resp.SMTPResponse = "domain accepts all recipients (catch-all)"
		} else if result.SMTP.Deliverable {
			resp.SMTPResponse = "250 OK recipient deliverable"
		} else if !result.SMTP.HostExists {
			resp.SMTPResponse = "smtp host unreachable"
		} else {
			resp.SMTPResponse = "550 mailbox rejected"
		}
	} else {
		resp.SMTPReachable = false
		resp.SMTPDeliverable = false
		resp.SMTPResponse = "smtp check unavailable"
	}

	resp.Status = ClassifyStatus(resp)
	return resp
}

func (s *Service) applyMockSMTPCheck(username, domain string, resp *VerifyResponse) {
	switch {
	case strings.Contains(username, "catchall") || strings.Contains(username, "catch-all") || strings.HasPrefix(domain, "catchall."):
		resp.SMTPReachable = true
		resp.SMTPDeliverable = true
		resp.IsCatchAll = true
		resp.SMTPResponse = "mock: domain detected as catch-all"
	case strings.Contains(username, "invalid") || strings.Contains(username, "bounce") || strings.Contains(username, "undeliverable"):
		resp.SMTPReachable = true
		resp.SMTPDeliverable = false
		resp.IsCatchAll = false
		resp.SMTPResponse = "mock: 550 5.1.1 user unknown"
	case strings.Contains(username, "timeout") || strings.Contains(username, "unreachable"):
		resp.SMTPReachable = false
		resp.SMTPDeliverable = false
		resp.IsCatchAll = false
		resp.SMTPResponse = "mock: smtp port 25 timeout"
	default:
		resp.SMTPReachable = true
		resp.SMTPDeliverable = true
		resp.IsCatchAll = false
		resp.SMTPResponse = "mock: 250 OK deliverable"
	}
}

// VerifyBatch verifies a list of emails preserving input order.
func (s *Service) VerifyBatch(emails []string) []VerifyResponse {
	results := make([]VerifyResponse, len(emails))
	for i, email := range emails {
		results[i] = s.Verify(email)
	}
	return results
}

// ClassifyStatus enforces the hard B2B red line:
// catch_all and disposable emails can NEVER be classified as VALID.
func ClassifyStatus(resp VerifyResponse) string {
	if !resp.SyntaxValid || resp.IsDisposable || !resp.HasMXRecords {
		return StatusInvalid
	}
	if resp.IsCatchAll {
		return StatusRisky
	}
	if !resp.SMTPReachable {
		return StatusRisky
	}
	if !resp.SMTPDeliverable {
		return StatusInvalid
	}
	return StatusValid
}
