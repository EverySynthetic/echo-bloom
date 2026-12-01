param([string]$Path)
$errs = $null; $tok = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile($Path, [ref]$tok, [ref]$errs)
$out = [ordered]@{ parse_errors = @($errs | ForEach-Object { $_.Message }) }
$assign = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.AssignmentStatementAst] -and $n.Left.Extent.Text -eq '$worker' }, $true) | Select-Object -First 1
$sb = $assign.Right.FindAll({ param($n) $n -is [System.Management.Automation.Language.ScriptBlockExpressionAst] }, $true) | Select-Object -First 1
$wStart = $sb.Extent.StartOffset; $wEnd = $sb.Extent.EndOffset
$funcs = $ast.FindAll({ param($n) $n -is [System.Management.Automation.Language.FunctionDefinitionAst] }, $true)
$inside  = @($funcs | Where-Object { $_.Extent.StartOffset -ge $wStart -and $_.Extent.EndOffset -le $wEnd } | ForEach-Object { $_.Name })
$outside = @($funcs | Where-Object { $_.Extent.EndOffset -le $wStart -or $_.Extent.StartOffset -ge $wEnd } | ForEach-Object { $_.Name })
$calls = @($sb.FindAll({ param($n) $n -is [System.Management.Automation.Language.CommandAst] }, $true) | ForEach-Object { $_.GetCommandName() } | Where-Object { $_ } | Sort-Object -Unique)
$bad = @($calls | Where-Object { ($outside -contains $_) -and ($inside -notcontains $_) })
$out.worker_found = [bool]$sb; $out.outside_functions_called_in_worker = $bad
$out | ConvertTo-Json -Compress
