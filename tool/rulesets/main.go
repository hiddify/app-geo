// Compiles each app's rule sets (.srs) into plain sites and IP addresses, so the app can list them (iOS App-based
// routing) without reading the .srs format itself. tool/app_list/bundle.py puts them in ios.json.
//
//	cd tool/rulesets && go run . -apps ../../apps -out ../../build
//
// build/rule-sets.json: [{"id", "domains", "domainSuffixes", "domainKeywords", "domainRegexes", "ipCidrs"}], id = the
// app's source file name.
// build/report.md: per app, the counts, every rule set that failed to download or read (the build then fails), and
// the rules left out (see addRules).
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

// fetched holds each rule set already downloaded: apps of one company share some.
var fetched = map[string][]byte{}

// fetch downloads url, asking again after a network error, a rate limit or a server error: one passing failure
// would stop the whole build.
func fetch(url string) ([]byte, error) {
	if data, ok := fetched[url]; ok {
		return data, nil
	}
	var err error
	for attempt := 0; attempt < 4; attempt++ {
		if attempt > 0 {
			time.Sleep(time.Duration(attempt*attempt) * 2 * time.Second)
		}
		var data []byte
		var retry bool
		data, retry, err = fetchOnce(url)
		if err == nil {
			fetched[url] = data
			return data, nil
		}
		if !retry {
			break
		}
	}
	return nil, err
}

func fetchOnce(url string) (data []byte, retry bool, err error) {
	resp, err := client.Get(url)
	if err != nil {
		return nil, true, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != 200 {
		return nil, resp.StatusCode == 429 || resp.StatusCode >= 500, fmt.Errorf("HTTP %d", resp.StatusCode)
	}
	data, err = io.ReadAll(resp.Body)
	return data, err != nil, err
}

// add merges one rule set into the app. It returns the rules it left out (see addRules).
func add(app *appRules, url string) ([]string, error) {
	data, err := fetch(url)
	if err != nil {
		return nil, err
	}
	set, err := srs.Read(bytes.NewReader(data), true)
	if err != nil {
		return nil, fmt.Errorf("read: %w", err)
	}
	// the set's own JSON form ({"version", "rules"}) stays the same across sing-box versions
	all, err := json.Marshal(set)
	if err != nil {
		return nil, fmt.Errorf("read: %w", err)
	}
	skipped, err := addRules(app, all)
	if err != nil {
		return nil, fmt.Errorf("read: %w", err)
	}
	return skipped, nil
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
		var parsed struct {
			Network appSource `json:"network"`
		}
		if err := json.Unmarshal(raw, &parsed); err != nil {
			panic(fmt.Errorf("%s: %w", name, err))
		}
		app := parsed.Network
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
	report.WriteString("## Rule sets (iOS)\n\n| App | Sites | IPs | Problems |\n|---|---:|---:|---|\n")
	failed := 0
	var broken []string // rule sets that failed to download or read
	all := []*appRules{}
	for _, id := range ids {
		src := sources[id]
		app := &appRules{ID: id}
		var problems []string
		for _, url := range src.RuleSets {
			skipped, err := add(app, url)
			if err != nil {
				problems = append(problems, fmt.Sprintf("%s: %v", url, err))
				broken = append(broken, fmt.Sprintf("%s: %s: %v", id, url, err))
			}
			for _, s := range skipped {
				problems = append(problems, fmt.Sprintf("%s: %s", url, s))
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
		sites := len(app.Domains) + len(app.DomainSuffixes) + len(app.DomainKeywords) + len(app.DomainRegexes)
		if sites+len(app.IPCidrs) == 0 {
			problems = append(problems, "no sites or IP addresses")
		}
		if len(problems) > 0 {
			failed++
		}
		fmt.Fprintf(&report, "| %s | %d | %d | %s |\n", id, sites, len(app.IPCidrs),
			strings.ReplaceAll(strings.Join(problems, "<br>"), "|", "\\|"))
	}
	// an intermediate file: bundle.py writes what the app reads
	whole, _ := json.Marshal(all)
	if err := os.WriteFile(filepath.Join(*outDir, "rule-sets.json"), whole, 0o644); err != nil {
		panic(err)
	}
	fmt.Fprintf(&report, "\n%d apps, %d with problems.\n", len(ids), failed)
	if err := os.WriteFile(filepath.Join(*outDir, "report.md"), []byte(report.String()), 0o644); err != nil {
		panic(err)
	}
	fmt.Printf("%d apps, %d with problems\n", len(ids), failed)
	// a rule set that failed would leave its apps without those sites, and a user who picks one keeps the short
	// rule: publish nothing, so the dist branch keeps the last complete build
	if len(broken) > 0 {
		for _, b := range broken {
			fmt.Fprintln(os.Stderr, b)
		}
		fmt.Fprintf(os.Stderr, "%d rule sets failed to download or read\n", len(broken))
		os.Exit(1)
	}
}
