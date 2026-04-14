$ws = New-Object -ComObject WScript.Shell
$desktop = [System.Environment]::GetFolderPath('Desktop')
$sc = $ws.CreateShortcut("$desktop\wjx_tool.lnk")
$sc.TargetPath = 'C:\ai_worker\wjx_data_tool\wjx_tool.bat'
$sc.WorkingDirectory = 'C:\ai_worker'
$sc.IconLocation = 'C:\Windows\System32\shell32.dll,13'
$sc.Save()
Write-Host "Shortcut created: $desktop\wjx_tool.lnk"
