param(
    [Parameter(Mandatory = $true)]
    [string]$Repository,

    [bool]$RequireBranchPolicyCheck = $true
)

$ErrorActionPreference = "Stop"

function Test-GhAuth {
    gh auth status 1>$null
}

function Ensure-RemoteBranch {
    param(
        [string]$Branch,
        [string]$SourceRef
    )

    $exists = gh api "repos/$Repository/branches/$Branch" 2>$null
    if ($LASTEXITCODE -eq 0) {
        return
    }

    $source = gh api "repos/$Repository/git/ref/heads/$SourceRef" --jq ".object.sha"
    gh api "repos/$Repository/git/refs" `
        --method POST `
        -f ref="refs/heads/$Branch" `
        -f sha="$source" `
        1>$null
}

function Protect-Branch {
    param(
        [string]$Branch
    )

    $statusChecks = $null
    if ($RequireBranchPolicyCheck) {
        $statusChecks = @{
            strict = $true
            contexts = @("Validate branch flow")
        }
    }

    $body = @{
        required_status_checks = $statusChecks
        enforce_admins = $true
        required_pull_request_reviews = @{
            required_approving_review_count = 1
            dismiss_stale_reviews = $true
            require_code_owner_reviews = $false
            require_last_push_approval = $false
        }
        restrictions = $null
        required_linear_history = $true
        allow_force_pushes = $false
        allow_deletions = $false
        block_creations = $false
        required_conversation_resolution = $true
        lock_branch = $false
        allow_fork_syncing = $true
    } | ConvertTo-Json -Depth 10

    $body | gh api "repos/$Repository/branches/$Branch/protection" `
        --method PUT `
        --input - `
        --header "Accept: application/vnd.github+json" `
        1>$null
}

Test-GhAuth
Ensure-RemoteBranch -Branch "dev" -SourceRef "main"
Protect-Branch -Branch "main"
Protect-Branch -Branch "dev"

Write-Host "Branch protection configured for $Repository."
