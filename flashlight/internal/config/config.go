package config

import (
	"errors"
	"fmt"
	"net/url"
	"os"
	"strings"
	"time"
)

var ErrMissingRequiredValue = errors.New("missing required value")
var ErrInvalidValue = errors.New("invalid value")

type environment string

const (
	production  environment = "production"
	staging     environment = "staging"
	development environment = "development"
)

type Config struct {
	cloudSQLUnixSocketPath string
	dBPassword             string
	dBUsername             string
	sentryDSN              string
	hypixelAPIKey          string
	urchinAPIKey           string
	port                   string
	env                    environment
	blockedIPs             []string
	blockedUserAgents      []string
	blockedUserIDs         []string
	blockedIPsSHA256Hex    []string
	// authChallengeSigningKeys are the HMAC keys for the anonymous-login
	// proof-of-work challenges, newline-delimited and base64-encoded. The
	// first one signs; the rest are still accepted, which is how a key is
	// rotated without invalidating outstanding challenges. Secret.
	authChallengeSigningKeys []string
	// authSessionSigningKeys are the HMAC keys for stateless auth session
	// handles, same format as the challenge keys. A separate list on
	// purpose: two signed blobs that differ only by shape are one refactor
	// away from cross-protocol confusion. Dropping a key from the list logs
	// out every session signed with it. Secret.
	authSessionSigningKeys []string
	// authFlowSigningKeys are the HMAC keys for the Microsoft sign-in flow
	// cookie and result token, same format as the keys above. Its own list,
	// so a flow token can never verify as a session or a challenge. Dropping
	// a key only fails sign-ins in flight (≤10 min). Secret.
	authFlowSigningKeys []string
	// azureClientID, azureClientSecret and azureRedirectURI identify the
	// Entra app registration Microsoft sign-in runs against, one per
	// environment. Only the secret is secret. Empty in development unless
	// set, which leaves Microsoft sign-in off.
	azureClientID     string
	azureClientSecret string
	azureRedirectURI  string
	// azureClientSecretExpiresAt is when the Entra client secret dies, at UTC
	// midnight. Hand-recorded: nothing in the secret says when it expires,
	// and Entra sends no warning. Not secret. Zero in development.
	azureClientSecretExpiresAt time.Time
	// userUploadsBucket is the GCS bucket for user uploads. Empty in
	// development unless set, which stores uploads in memory.
	userUploadsBucket string
	// clientBuildKey and clientTimeKeys verify the optional, experimental
	// client build and clock headers. Optional everywhere. Secret.
	clientBuildKeys []string
	clientTimeKeys  []string
}

const azureClientSecretName = "azure-client-secret"

// expiryWarningWindow is how far ahead of expiry warnings start.
const expiryWarningWindow = 56 * 24 * time.Hour

func (c *Config) CloudSQLUnixSocketPath() string {
	return c.cloudSQLUnixSocketPath
}

func (c *Config) DBPassword() string {
	return c.dBPassword
}

func (c *Config) DBUsername() string {
	return c.dBUsername
}

func (c *Config) SentryDSN() string {
	return c.sentryDSN
}

func (c *Config) HypixelAPIKey() string {
	return c.hypixelAPIKey
}

func (c *Config) UrchinAPIKey() string {
	return c.urchinAPIKey
}

func (c *Config) Port() string {
	return c.port
}

func (c *Config) IsProduction() bool {
	return c.env == production
}

func (c *Config) IsStaging() bool {
	return c.env == staging
}

func (c *Config) IsDevelopment() bool {
	return c.env == development
}

func (c *Config) BlockedIPs() []string {
	return c.blockedIPs
}

func (c *Config) BlockedUserAgents() []string {
	return c.blockedUserAgents
}

func (c *Config) BlockedUserIDs() []string {
	return c.blockedUserIDs
}

func (c *Config) BlockedIPsSHA256Hex() []string {
	return c.blockedIPsSHA256Hex
}

func (c *Config) AuthChallengeSigningKeys() []string {
	return c.authChallengeSigningKeys
}

func (c *Config) AuthSessionSigningKeys() []string {
	return c.authSessionSigningKeys
}

func (c *Config) AuthFlowSigningKeys() []string {
	return c.authFlowSigningKeys
}

func (c *Config) AzureClientID() string {
	return c.azureClientID
}

func (c *Config) AzureClientSecret() string {
	return c.azureClientSecret
}

func (c *Config) AzureRedirectURI() string {
	return c.azureRedirectURI
}

func (c *Config) AzureClientSecretExpiresAt() time.Time {
	return c.azureClientSecretExpiresAt
}

func (c *Config) UserUploadsBucket() string {
	return c.userUploadsBucket
}

func (c *Config) ClientBuildKeys() []string {
	return c.clientBuildKeys
}

func (c *Config) ClientTimeKeys() []string {
	return c.clientTimeKeys
}

// AzureClientSecretDaysUntilExpiry counts whole calendar days from now until
// the secret expires, in UTC. Negative once expired. Calendar days rather
// than 24h spans, so the result doesn't depend on the time of day a caller
// happens to run.
func (c *Config) AzureClientSecretDaysUntilExpiry(now time.Time) int {
	expiryDay := c.azureClientSecretExpiresAt.UTC().Truncate(24 * time.Hour)
	today := now.UTC().Truncate(24 * time.Hour)
	return int(expiryDay.Sub(today).Hours() / 24)
}

// AzureClientSecretExpiryWarning returns a non-nil error when the secret is
// within expiryWarningWindow of expiring, or has expired. nil means nothing
// worth reporting.
//
// The text is constant per rung: the caller fingerprints Sentry issues on it,
// so a day count here would file a fresh issue every day.
func (c *Config) AzureClientSecretExpiryWarning(now time.Time) error {
	days := c.AzureClientSecretDaysUntilExpiry(now)
	switch {
	case days <= 0:
		return fmt.Errorf("credential %q has EXPIRED", azureClientSecretName)
	case days > int(expiryWarningWindow.Hours()/24):
		return nil
	case days < 7:
		return fmt.Errorf("credential %q expires in less than a week", azureClientSecretName)
	case days < 14:
		return fmt.Errorf("credential %q expires in 1 week", azureClientSecretName)
	default:
		return fmt.Errorf("credential %q expires in %d weeks", azureClientSecretName, days/7)
	}
}

// Return a string representation suitable for logging etc
func (c *Config) NonSensitiveString() string {
	return fmt.Sprintf("Config{env: %s, port: %s ...}", string(c.env), c.port)
}

func ConfigFromEnv() (Config, error) {
	missingKey := func(key string) (Config, error) {
		return Config{}, fmt.Errorf("%w: %s", ErrMissingRequiredValue, key)
	}

	var env environment
	rawEnv, ok := os.LookupEnv("FLASHLIGHT_ENVIRONMENT")
	if !ok {
		return missingKey("FLASHLIGHT_ENVIRONMENT")
	}
	switch rawEnv {
	case "production":
		env = production
	case "staging":
		env = staging
	case "development":
		env = development
	default:
		return Config{}, fmt.Errorf("%w: FLASHLIGHT_ENVIRONMENT (%s)", ErrInvalidValue, rawEnv)
	}
	if string(env) == "" {
		panic("logic error: env is empty")
	}

	requireEnv := env == production || env == staging

	cloudSQLUnixSocketPath := os.Getenv("CLOUDSQL_UNIX_SOCKET")
	dbPassword := os.Getenv("DB_PASSWORD")
	dbUsername := os.Getenv("DB_USERNAME")
	sentryDSN := os.Getenv("SENTRY_DSN")
	hypixelAPIKey := os.Getenv("HYPIXEL_API_KEY")
	urchinAPIKey := os.Getenv("URCHIN_API_KEY")

	port := "8080"
	rawPort, ok := os.LookupEnv("PORT")
	if ok {
		port = rawPort
	}

	if env == production || env == staging {
		if cloudSQLUnixSocketPath == "" {
			return missingKey("CLOUDSQL_UNIX_SOCKET")
		}
		if dbUsername == "" {
			return missingKey("DB_USERNAME")
		}
		if dbPassword == "" {
			return missingKey("DB_PASSWORD")
		}
		if sentryDSN == "" {
			return missingKey("SENTRY_DSN")
		}
		if hypixelAPIKey == "" {
			return missingKey("HYPIXEL_API_KEY")
		}
		if urchinAPIKey == "" {
			return missingKey("URCHIN_API_KEY")
		}
	}

	blockedIPs, ok := lookupNewlineDelimitedEnv("BLOCKED_IPS")
	if requireEnv && !ok {
		return missingKey("BLOCKED_IPS")
	}
	blockedUserAgents, ok := lookupNewlineDelimitedEnv("BLOCKED_USER_AGENTS")
	if requireEnv && !ok {
		return missingKey("BLOCKED_USER_AGENTS")
	}
	blockedUserIDs, ok := lookupNewlineDelimitedEnv("BLOCKED_USER_IDS")
	if requireEnv && !ok {
		return missingKey("BLOCKED_USER_IDS")
	}
	blockedIPsSHA256Hex, ok := lookupNewlineDelimitedEnv("BLOCKED_IPS_SHA256_HEX")
	if requireEnv && !ok {
		return missingKey("BLOCKED_IPS_SHA256_HEX")
	}
	// Development runs without it and generates an ephemeral key at
	// startup; production and staging must not, since a key that dies with
	// the process invalidates every outstanding challenge on each revision.
	//
	// Checked on length rather than the ok flag the blocklists use: a
	// secret version rotated to an empty value is *set*, so ok is true, and
	// an empty list is what sends main.go down the ephemeral-key path. The
	// blocklists are legitimately empty; a signing key never is.
	// Whitespace variants included: lookupNewlineDelimitedEnv drops blank
	// entries, so "\n" is an empty list here rather than a list of blanks.
	authChallengeSigningKeys, _ := lookupNewlineDelimitedEnv("AUTH_CHALLENGE_SIGNING_KEYS")
	if requireEnv && len(authChallengeSigningKeys) == 0 {
		return missingKey("AUTH_CHALLENGE_SIGNING_KEYS")
	}
	// Same shape and the same empty-value trap as the challenge keys above.
	// The cost of an ephemeral key is larger here, though: it invalidates
	// every session on restart, against 24h refresh chains, rather than a
	// 60s challenge window. Development accepts that and generates an
	// ephemeral key in main.go; production and staging must not.
	authSessionSigningKeys, _ := lookupNewlineDelimitedEnv("AUTH_SESSION_SIGNING_KEYS")
	if requireEnv && len(authSessionSigningKeys) == 0 {
		return missingKey("AUTH_SESSION_SIGNING_KEYS")
	}
	// Same shape and the same empty-value trap again.
	authFlowSigningKeys, _ := lookupNewlineDelimitedEnv("AUTH_FLOW_SIGNING_KEYS")
	if requireEnv && len(authFlowSigningKeys) == 0 {
		return missingKey("AUTH_FLOW_SIGNING_KEYS")
	}
	// Required in production and staging: an alarm that is silently not
	// configured is worse than no alarm. Rejected everywhere when it doesn't
	// parse, since a mistyped date is a warning that never fires.
	var azureClientSecretExpiresAt time.Time
	rawAzureClientSecretExpiresAt := strings.TrimSpace(os.Getenv("AZURE_CLIENT_SECRET_EXPIRES_AT"))
	if rawAzureClientSecretExpiresAt == "" {
		if requireEnv {
			return missingKey("AZURE_CLIENT_SECRET_EXPIRES_AT")
		}
	} else {
		parsed, err := time.Parse(time.DateOnly, rawAzureClientSecretExpiresAt)
		if err != nil {
			return Config{}, fmt.Errorf("%w: AZURE_CLIENT_SECRET_EXPIRES_AT (%s)", ErrInvalidValue, rawAzureClientSecretExpiresAt)
		}
		azureClientSecretExpiresAt = parsed
	}

	azureClientID := strings.TrimSpace(os.Getenv("AZURE_CLIENT_ID"))
	azureClientSecret := strings.TrimSpace(os.Getenv("AZURE_CLIENT_SECRET"))
	azureRedirectURI := strings.TrimSpace(os.Getenv("AZURE_REDIRECT_URI"))
	if requireEnv {
		if azureClientID == "" {
			return missingKey("AZURE_CLIENT_ID")
		}
		if azureClientSecret == "" {
			return missingKey("AZURE_CLIENT_SECRET")
		}
		if azureRedirectURI == "" {
			return missingKey("AZURE_REDIRECT_URI")
		}
	}
	// All or nothing, because main.go registers the sign-in routes when the
	// client id is set.
	azureSet := 0
	for _, value := range []string{azureClientID, azureClientSecret, azureRedirectURI} {
		if value != "" {
			azureSet++
		}
	}
	if azureSet != 0 && azureSet != 3 {
		return Config{}, fmt.Errorf("%w: AZURE_CLIENT_ID, AZURE_CLIENT_SECRET and AZURE_REDIRECT_URI must be set together", ErrInvalidValue)
	}
	// Rejected everywhere: Entra matches it byte for byte, so a malformed
	// value is a sign-in that fails only after the user has consented.
	if azureRedirectURI != "" && !isValidRedirectURI(azureRedirectURI) {
		return Config{}, fmt.Errorf("%w: AZURE_REDIRECT_URI (%s)", ErrInvalidValue, azureRedirectURI)
	}

	userUploadsBucket := strings.TrimSpace(os.Getenv("USER_UPLOADS_BUCKET"))
	if requireEnv && userUploadsBucket == "" {
		return missingKey("USER_UPLOADS_BUCKET")
	}

	clientBuildKeys, _ := lookupNewlineDelimitedEnv("CLIENT_BUILD_KEYS")
	clientTimeKeys, _ := lookupNewlineDelimitedEnv("CLIENT_TIME_KEYS")

	return Config{
		clientBuildKeys: clientBuildKeys,
		clientTimeKeys:  clientTimeKeys,

		cloudSQLUnixSocketPath: cloudSQLUnixSocketPath,
		dBPassword:             dbPassword,
		dBUsername:             dbUsername,
		sentryDSN:              sentryDSN,
		hypixelAPIKey:          hypixelAPIKey,
		urchinAPIKey:           urchinAPIKey,
		port:                   port,
		env:                    env,
		blockedIPs:             blockedIPs,
		blockedUserAgents:      blockedUserAgents,
		blockedUserIDs:         blockedUserIDs,
		blockedIPsSHA256Hex:    blockedIPsSHA256Hex,

		authChallengeSigningKeys: authChallengeSigningKeys,
		authSessionSigningKeys:   authSessionSigningKeys,
		authFlowSigningKeys:      authFlowSigningKeys,

		azureClientID:              azureClientID,
		azureClientSecret:          azureClientSecret,
		azureRedirectURI:           azureRedirectURI,
		azureClientSecretExpiresAt: azureClientSecretExpiresAt,

		userUploadsBucket: userUploadsBucket,
	}, nil
}

func isValidRedirectURI(raw string) bool {
	u, err := url.Parse(raw)
	if err != nil {
		return false
	}
	return (u.Scheme == "https" || u.Scheme == "http") &&
		u.Host != "" &&
		u.RawQuery == "" && !u.ForceQuery &&
		u.Fragment == "" && !strings.Contains(raw, "#")
}

func lookupNewlineDelimitedEnv(key string) ([]string, bool) {
	value, ok := os.LookupEnv(key)
	if !ok {
		return []string{}, false
	}

	if value == "" {
		return []string{}, true
	}

	// Entries that are empty once trimmed are dropped. A trailing newline or a
	// comment-only line is routine in a hand-edited secret, and a blank entry
	// is matched with slices.Contains like any other — so keeping it blocks
	// every request whose user agent or user id is absent.
	parts := make([]string, 0, strings.Count(value, "\n")+1)
	for part := range strings.SplitSeq(value, "\n") {
		// Strip comment (everything from the first # onwards)
		if hashIndex := strings.Index(part, "#"); hashIndex != -1 {
			part = part[:hashIndex]
		}
		part = strings.TrimSpace(part)
		if part == "" {
			continue
		}
		parts = append(parts, part)
	}

	return parts, true
}
