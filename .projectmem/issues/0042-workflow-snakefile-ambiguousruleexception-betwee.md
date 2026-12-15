# #0042 workflow/Snakefile: AmbiguousRuleException between annovar_annotate and annovar_annotate_germline because {prefix} matched '<sample>_germline' and '<sample>.germline'

- 2026-12-15T12:57:20Z `issue`: workflow/Snakefile: AmbiguousRuleException between annovar_annotate and annovar_annotate_germline because {prefix} matched '<sample>_germline' and '<sample>.germline'
- 2026-12-15T12:59:13Z `fix`: Added wildcard_constraints for prefix in workflow/Snakefile using exact call_prefixes() so {prefix} cannot match '<sample>_germline' or '<sample>.germline'; verified dry-run DAG for all 3 modes
