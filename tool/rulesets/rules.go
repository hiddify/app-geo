package main

import (
	"encoding/json"
	"fmt"
	"sort"
	"strings"
)

// plainKeys are the fields a default rule may hold and still be a plain list of sites and IP addresses.
var plainKeys = map[string]bool{"type": true, "invert": true, "domain": true, "domain_suffix": true,
	"domain_keyword": true, "domain_regex": true, "ip_cidr": true}

// list is one field of a rule. sing-box writes a list that holds one value as that value alone
// (badoption.Listable), so a field is either a string or a list of strings.
type list []string

func (l *list) UnmarshalJSON(data []byte) error {
	var one string
	if err := json.Unmarshal(data, &one); err == nil {
		*l = list{one}
		return nil
	}
	return json.Unmarshal(data, (*[]string)(l))
}

// plainRule is a headless rule in sing-box's JSON form: a default rule, or a logical one with nested rules.
type plainRule struct {
	Type          string            `json:"type"`
	Mode          string            `json:"mode"`
	Invert        bool              `json:"invert"`
	Domain        list              `json:"domain"`
	DomainSuffix  list              `json:"domain_suffix"`
	DomainKeyword list              `json:"domain_keyword"`
	DomainRegex   list              `json:"domain_regex"`
	IPCidr        list              `json:"ip_cidr"`
	Rules         []json.RawMessage `json:"rules"`
}

// addRules merges a rule set, in sing-box's JSON form ({"version", "rules"}), into the app. A rule that is not a
// plain match (inverted, or a logical "and") can't become a list of sites: it is left out and named in skipped.
func addRules(app *appRules, setJSON []byte) (skipped []string, err error) {
	var set struct {
		Rules []json.RawMessage `json:"rules"`
	}
	if err := json.Unmarshal(setJSON, &set); err != nil {
		return nil, err
	}
	var walk func(raw json.RawMessage) error
	walk = func(raw json.RawMessage) error {
		var r plainRule
		if err := json.Unmarshal(raw, &r); err != nil {
			return err
		}
		var keys map[string]json.RawMessage
		if err := json.Unmarshal(raw, &keys); err != nil {
			return err
		}
		if r.Type != "logical" {
			// any other condition (port, network, process_name...) narrows the match: its sites alone would
			// catch more than the rule does
			var other []string
			for k := range keys {
				if !plainKeys[k] {
					other = append(other, k)
				}
			}
			if len(other) > 0 {
				sort.Strings(other)
				skipped = append(skipped, fmt.Sprintf("rule with other conditions (%s) left out", strings.Join(other, ", ")))
				return nil
			}
			// an AdGuard rule, for one, has no JSON form: its sites would be lost without a word
			if len(r.Domain)+len(r.DomainSuffix)+len(r.DomainKeyword)+len(r.DomainRegex)+len(r.IPCidr) == 0 {
				skipped = append(skipped, "rule with no sites or IP addresses left out")
				return nil
			}
		}
		if r.Invert {
			skipped = append(skipped, "inverted rule left out")
			return nil
		}
		if r.Type == "logical" {
			if r.Mode != "or" {
				skipped = append(skipped, fmt.Sprintf("logical %q rule left out", r.Mode))
				return nil
			}
			for _, nested := range r.Rules {
				if err := walk(nested); err != nil {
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
	for _, rule := range set.Rules {
		if err := walk(rule); err != nil {
			return skipped, err
		}
	}
	return skipped, nil
}
