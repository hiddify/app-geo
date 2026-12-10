// Compiles each app's rule sets (.srs) into one plain JSON file of its sites and IP addresses, so an app can list
// them (iOS App-based routing) without reading the .srs format itself.
//
//	cd tool/rulesets && go run . -apps ../../apps -out ../../dist
//
// dist/rule-sets.json:  one file for every app: [{"id", "domains", "domainSuffixes", "domainKeywords", "domainRegexes", "ipCidrs", "sources"}]
// dist/report.md:     per app, the counts, the file size, and every rule set that failed to download or read.
package main

import (
	"bytes"
	"encoding/json"
	"flag"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"time"

	"github.com/sagernet/sing-box/common/srs"
)

type appRules struct {
	ID             string   `json:"id"`
	Domains        []string `json:"domains"`
	DomainSuffixes []string `json:"domainSuffixes"`
	DomainKeywords []string `json:"domainKeywords"`
	DomainRegexes  []string `json:"domainRegexes"`
	IPCidrs        []string `json:"ipCidrs"`
	Sources        []string `json:"sources"`
}

// appSource is an app file's network block: its rule sets, and the domains and IP ranges added to or removed from them.
type appSource struct {
	RuleSets       []string `json:"ruleSets"`
	Domains        []string `json:"domains"`
	IPCidrs        []string `json:"ipCidrs"`
	RemovedDomains []string `json:"removedDomains"`
	RemovedIPCidrs []string `json:"removedIpCidrs"`
}

// without drops every entry of remove from a and b, and names each one neither holds: an edit that no longer
// matches its rule set.
func without(a, b, remove []string) ([]string, []string, []string) {
	drop := map[string]bool{}
	for _, r := range remove {
		drop[r] = true
	}
	found := map[string]bool{}
	keep := func(list []string) []string {
		out := []string{}
		for _, v := range list {
			if drop[v] {
				found[v] = true
				continue
			}
			out = append(out, v)
		}
		return out
	}
	a, b = keep(a), keep(b)
	var missing []string
	for _, r := range remove {
		if !found[r] {
			missing = append(missing, "removed but not in the rule sets: "+r)
		}
	}
	return a, b, missing
}

var client = &http.Client{Timeout: 60 * time.Second}

func fetch(url string) ([]byte, error) {
	resp, err := client.Get(url)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return nil, fmt.Errorf("HTTP %d", resp.StatusCode)
	}
	return io.ReadAll(resp.Body)
}

// add merges one rule set's headless rules (and the rules nested in logical ones) into the app.
func add(app *appRules, url string) error {
	data, err := fetch(url)
	if err != nil {
		return err
	}
	set, err := srs.Read(bytes.NewReader(data), true)
	if err != nil {
		return fmt.Errorf("read: %w", err)
	}
	var walk func(any)
	walk = func(rule any) {
		raw, _ := json.Marshal(rule)
		var r struct {
			Domain        []string          `json:"domain"`
			DomainSuffix  []string          `json:"domain_suffix"`
			DomainKeyword []string          `json:"domain_keyword"`
			DomainRegex   []string          `json:"domain_regex"`
			IPCidr        []string          `json:"ip_cidr"`
			Rules         []json.RawMessage `json:"rules"`
		}
		_ = json.Unmarshal(raw, &r)
		app.Domains = append(app.Domains, r.Domain...)
		app.DomainSuffixes = append(app.DomainSuffixes, r.DomainSuffix...)
		app.DomainKeywords = append(app.DomainKeywords, r.DomainKeyword...)
		app.DomainRegexes = append(app.DomainRegexes, r.DomainRegex...)
		app.IPCidrs = append(app.IPCidrs, r.IPCidr...)
		for _, nested := range r.Rules {
			var n any
			_ = json.Unmarshal(nested, &n)
			walk(n)
		}
	}
	// the set's own JSON form ({"version", "rules"}) stays the same across sing-box versions
	all, _ := json.Marshal(set)
	var plain struct {
		Rules []json.RawMessage `json:"rules"`
	}
	_ = json.Unmarshal(all, &plain)
	for _, rule := range plain.Rules {
		var r any
		_ = json.Unmarshal(rule, &r)
		walk(r)
	}
	return nil
}

func unique(list []string) []string {
	seen := map[string]bool{}
	out := []string{}
	for _, s := range list {
		s = strings.TrimSpace(s)
		if s != "" && !seen[s] {
			seen[s] = true
			out = append(out, s)
		}
	}
	sort.Strings(out)
	return out
}

func main() {
	appsDir := flag.String("apps", "../../apps", "the apps folder: each app's ruleSets")
	outDir := flag.String("out", "dist", "output folder")
	flag.Parse()

	// every app file's network block, by app id (the file name)
	sources := map[string]appSource{}
	files, err := filepath.Glob(filepath.Join(*appsDir, "*.json"))
	if err != nil {
		panic(err)
	}
	for _, file := range files {
		name := filepath.Base(file)
		if strings.HasPrefix(name, "_") {
			continue
		}
		raw, err := os.ReadFile(file)
		if err != nil {
			panic(err)
		}
		var file struct {
			Network appSource `json:"network"`
		}
		if err := json.Unmarshal(raw, &file); err != nil {
			panic(fmt.Errorf("%s: %w", name, err))
		}
		app := file.Network
		if len(app.RuleSets)+len(app.Domains)+len(app.IPCidrs) > 0 {
			sources[strings.TrimSuffix(name, ".json")] = app
		}
	}
	if err := os.MkdirAll(*outDir, 0o755); err != nil {
		panic(err)
	}
	ids := make([]string, 0, len(sources))
	for id := range sources {
		ids = append(ids, id)
	}
	sort.Strings(ids)

	var report strings.Builder
	report.WriteString("# Compiled rule sets\n\n| App | Sites | IPs | Size | Problems |\n|---|---:|---:|---:|---|\n")
	failed := 0
	all := []*appRules{}
	for _, id := range ids {
		src := sources[id]
		app := &appRules{ID: id, Sources: src.RuleSets}
		var problems []string
		for _, url := range src.RuleSets {
			if err := add(app, url); err != nil {
				problems = append(problems, fmt.Sprintf("%s: %v", url, err))
			}
		}
		// the app file's edits: its own domains (each with its subdomains) and IP ranges in, wrong entries out
		app.DomainSuffixes = append(app.DomainSuffixes, src.Domains...)
		app.IPCidrs = append(app.IPCidrs, src.IPCidrs...)
		var missing []string
		app.Domains, app.DomainSuffixes, missing = without(app.Domains, app.DomainSuffixes, src.RemovedDomains)
		problems = append(problems, missing...)
		app.IPCidrs, _, missing = without(app.IPCidrs, nil, src.RemovedIPCidrs)
		problems = append(problems, missing...)
		app.Domains, app.DomainSuffixes = unique(app.Domains), unique(app.DomainSuffixes)
		app.DomainKeywords, app.DomainRegexes, app.IPCidrs = unique(app.DomainKeywords), unique(app.DomainRegexes), unique(app.IPCidrs)
		all = append(all, app)
		out, _ := json.Marshal(app)
		sites := len(app.Domains) + len(app.DomainSuffixes) + len(app.DomainKeywords) + len(app.DomainRegexes)
		if len(problems) > 0 {
			failed++
		}
		fmt.Fprintf(&report, "| %s | %d | %d | %.1f KB | %s |\n", id, sites, len(app.IPCidrs), float64(len(out))/1024,
			strings.ReplaceAll(strings.Join(problems, "<br>"), "|", "\\|"))
	}
	// one file for every app: the app downloads and caches it as it does Hiddify's app list
	// indented, so a person can read it and its diffs; gzip keeps the download about the same
	whole, _ := json.MarshalIndent(all, "", "  ")
	if err := os.WriteFile(filepath.Join(*outDir, "rule-sets.json"), append(whole, '\n'), 0o644); err != nil {
		panic(err)
	}
	fmt.Fprintf(&report, "\n%d apps, %d with problems; rule-sets.json %.1f KB.\n", len(ids), failed, float64(len(whole))/1024)
	if err := os.WriteFile(filepath.Join(*outDir, "report.md"), []byte(report.String()), 0o644); err != nil {
		panic(err)
	}
	fmt.Printf("%d apps, %d with problems\n", len(ids), failed)
}
