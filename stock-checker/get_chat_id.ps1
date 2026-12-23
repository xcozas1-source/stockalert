# Run locally, never in public GitHub Actions logs.
$token = Read-Host "Telegram bot token" -AsSecureString
$ptr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($token)
try {
  $plain = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($ptr)
  $reply = Invoke-RestMethod -Uri "https://api.telegram.org/bot$plain/getUpdates" -ErrorAction Stop
  $ids = @($reply.result | ForEach-Object { if ($_.message.chat.type -eq "private") { $_.message.chat.id } } | Sort-Object -Unique)
  if ($ids.Count -eq 0) { Write-Host "Geen privebericht gevonden. Stuur /start naar je bot en probeer opnieuw." }
  else { $ids | ForEach-Object { Write-Host "Telegram chat ID: $_" } }
} catch { Write-Host "Telegram-aanvraag mislukt. Controleer je token en of je /start hebt verzonden." }
finally { [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($ptr); Remove-Variable plain -ErrorAction SilentlyContinue }
