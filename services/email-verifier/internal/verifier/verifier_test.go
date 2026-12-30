package verifier

import "testing"

func newTestService() *Service {
	svc := NewService(Config{MockSMTPCheck: true})
	svc.mxLookup = func(domain string) ([]string, error) {
		switch domain {
		case "nomx.invalid", "dead-domain.xyz":
			return nil, nil
		default:
			return []string{"mx1." + domain}, nil
		}
	}
	return svc
}

func TestVerifyValidEmailInMockMode(t *testing.T) {
	svc := newTestService()
	res := svc.Verify("buyer@sunpeaksolar.example.com")

	if !res.SyntaxValid || !res.HasMXRecords || !res.SMTPReachable || !res.SMTPDeliverable {
		t.Fatalf("expected valid deliverable email, got %+v", res)
	}
	if res.IsCatchAll || res.IsDisposable || res.IsRoleAccount {
		t.Fatalf("unexpected risk flags set: %+v", res)
	}
	if res.Status != StatusValid {
		t.Fatalf("expected status VALID, got %s", res.Status)
	}
	if !res.Mocked {
		t.Fatalf("expected Mocked=true in MOCK_SMTP_CHECK mode")
	}
}

func TestRedLineCatchAllNeverValid(t *testing.T) {
	svc := newTestService()
	for _, email := range []string{
		"catchall@company.example.com",
		"sales@catchall.example.com",
	} {
		res := svc.Verify(email)
		if !res.IsCatchAll {
			t.Fatalf("expected is_catch_all=true for %s", email)
		}
		if res.Status == StatusValid {
			t.Fatalf("RED-LINE VIOLATION: catch-all email %s returned VALID", email)
		}
		if res.Status != StatusRisky {
			t.Fatalf("expected status RISKY for catch-all %s, got %s", email, res.Status)
		}
	}
}

func TestRedLineDisposableNeverValid(t *testing.T) {
	svc := newTestService()
	res := svc.Verify("tempuser@mailinator.com")

	if !res.IsDisposable {
		t.Fatalf("expected mailinator.com to be flagged disposable")
	}
	if res.Status == StatusValid {
		t.Fatalf("RED-LINE VIOLATION: disposable email returned VALID")
	}
	if res.Status != StatusInvalid {
		t.Fatalf("expected status INVALID for disposable email, got %s", res.Status)
	}
}

func TestRoleAccountAndInvalidCases(t *testing.T) {
	svc := newTestService()

	role := svc.Verify("info@sunpeaksolar.example.com")
	if !role.IsRoleAccount {
		t.Fatalf("expected info@ to be detected as role account")
	}
	if role.Status != StatusValid {
		t.Fatalf("expected deliverable non-catchall role account to be VALID, got %s", role.Status)
	}

	badSyntax := svc.Verify("not-an-email")
	if badSyntax.SyntaxValid || badSyntax.Status != StatusInvalid {
		t.Fatalf("expected invalid syntax -> INVALID, got %+v", badSyntax)
	}

	bounced := svc.Verify("bounce@sunpeaksolar.example.com")
	if bounced.Status != StatusInvalid {
		t.Fatalf("expected mock bounce -> INVALID, got %+v", bounced)
	}

	noMX := svc.Verify("hello@nomx.invalid")
	if noMX.HasMXRecords || noMX.Status != StatusInvalid {
		t.Fatalf("expected no MX -> INVALID, got %+v", noMX)
	}

	timeout := svc.Verify("timeout@sunpeaksolar.example.com")
	if timeout.Status != StatusRisky {
		t.Fatalf("expected unreachable SMTP -> RISKY, got %+v", timeout)
	}
}

func TestVerifyBatch(t *testing.T) {
	svc := newTestService()
	out := svc.VerifyBatch([]string{
		"alice@sunpeaksolar.example.com",
		"catchall@sunpeaksolar.example.com",
		"bad-syntax",
	})
	if len(out) != 3 {
		t.Fatalf("expected 3 results, got %d", len(out))
	}
	if out[0].Status != StatusValid || out[1].Status != StatusRisky || out[2].Status != StatusInvalid {
		t.Fatalf("unexpected batch statuses: %+v", out)
	}
}
