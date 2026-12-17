// Applies the supported validator-set action semantics without executing GovDAO.
package proposalcheck

const maxTotal = int64(1152921504606846975)
type Entry struct {
	Signer address
	Power int64
}

// Project returns total power before/after, group power before/after and
// active validator counts before/after. A zero action power removes a signer.
func Project(rows, changes []Entry, cohort []address) ([6]int64, string) {
	var result [6]int64
	if len(rows)<1 || len(rows)>128 || len(changes)<1 || len(changes)>32 || len(cohort)<1 || len(cohort)>128 {
		return [6]int64{}, "unsupported or incomplete data"
	}
	before := make(map[address]int64)
	next := make(map[address]int64)
	for _, row := range rows {
		if !row.Signer.IsValid() || row.Power <= 0 || row.Power > maxTotal-result[0] || before[row.Signer] != 0 {
			return [6]int64{}, "invalid baseline signer or power"
		}
		before[row.Signer] = row.Power
		next[row.Signer] = row.Power
		result[0] += row.Power
	}
	affected := make(map[address]bool)
	for _, change := range changes {
		if !change.Signer.IsValid() || affected[change.Signer] || change.Power < 0 || change.Power > maxTotal {
			return [6]int64{}, "invalid or conflicting action"
		}
		affected[change.Signer] = true
		if change.Power == 0 {
			if before[change.Signer] == 0 {
				return [6]int64{}, "cannot remove absent signer"
			}
			delete(next, change.Signer)
		} else {
			next[change.Signer] = change.Power
		}
	}
	if len(next)==0 || len(next)>128 {
		return [6]int64{}, "unsupported final set"
	}
	for _, power := range next {
		if power > maxTotal-result[1] {
			return [6]int64{}, "projected power overflow"
		}
		result[1] += power
	}
	seen := make(map[address]bool)
	for _, signer := range cohort {
		if (before[signer]==0 && next[signer]==0) || seen[signer] {
			return [6]int64{}, "unknown or repeated group signer"
		}
		seen[signer] = true
		result[2] += before[signer]
		result[3] += next[signer]
	}
	result[4],result[5] = int64(len(before)),int64(len(next))
	return result, ""
}
