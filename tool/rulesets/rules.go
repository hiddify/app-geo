package main

import (
	"encoding/json"
	"fmt"
)

// listOf is a rule field: sing-box writes a list with one entry as a plain string ("domain": "x.com"), so both forms
// are read.
type listOf []string

func (l *listOf) UnmarshalJSON(b []byte) error {
	if len(b) > 0 && b[0] == '"' {
		var s string
		if err := json.Unmarshal(b, &s); err != nil {
			return err
		}
		*l = listOf{s}
		return nil
	}
	var list []string
	if err := json.Unmarshal(b, &list); err != nil {
		return err
	}
	*l = list
	return nil
}

type rule struct {
	Type          string            `json:"type"`
	Mode          string            `json:"mode"`
	Invert        bool              `json:"invert"`
	Domain        listOf            `json:"domain"`
	DomainSuffix  listOf            `json:"domain_suffix"`
	DomainKeyword listOf            `json:"domain_keyword"`
	DomainRegex   listOf            `json:"domain_regex"`
	IPCidr        listOf            `json:"ip_cidr"`
	Rules         []json.RawMessage `json:"rules"`
}

// collect adds a rule set's sites and IP ranges, given in the set's JSON form ({"version", "rules"}), to app. An
// inverted rule or a logical "and" rule is not a plain list of sites, so it is left out and named in skipped.
func collect(app *appRules, setJSON []byte) (skipped []string, err error) {
	var set struct {
		Rules []json.RawMessage `json:"rules"`
	}
	if err := json.Unmarshal(setJSON, &set); err != nil {
		return nil, err
	}
	var walk func(raw json.RawMessage, path string) error
	walk = func(raw json.RawMessage, path string) error {
		var r rule
		if err := json.Unmarshal(raw, &r); err != nil {
			return fmt.Errorf("%s: %w", path, err)
		}
		switch {
		case r.Invert:
			skipped = append(skipped, path+": inverted rule left out")
			return nil
		case r.Type == "logical" && r.Mode == "and":
			skipped = append(skipped, path+`: logical "and" rule left out`)
			return nil
		case r.Type == "logical":
			for i, nested := range r.Rules {
				if err := walk(nested, fmt.Sprintf("%s.rules[%d]", path, i)); err != nil {
					return err
				}
			}
			return nil
		}
		app.Domains = append(app.Domains, r.Domain...)
		app.DomainSuffixes = append(app.DomainSuffixes, r.DomainSuffix...)
		app.DomainKeywords = append(app.DomainKeywords, r.DomainKeyword...)
		app.DomainRegexes = append(app.DomainRegexes, r.DomainRegex...)
		app.IPCidrs = append(app.IPCidrs, r.IPCidr...)
		return nil
	}
	for i, raw := range set.Rules {
		if err := walk(raw, fmt.Sprintf("rules[%d]", i)); err != nil {
			return skipped, err
		}
	}
	return skipped, nil
}
