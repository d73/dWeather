# Remove the locally signed Windows tile

The replacement package is `dWeather.Tile`. To remove it for the current user, run in Windows PowerShell:

```powershell
Get-AppxPackage -Name 'dWeather.Tile' | Remove-AppxPackage
```

To stop trusting the public certificate used for this local installation, run in Administrator PowerShell:

```powershell
Remove-Item -LiteralPath 'Cert:\LocalMachine\TrustedPeople\6FD719D22298891FF72BB8ED470CB33202F98BF4'
```

This removes the machine trust entry only. It leaves Derek's personally created certificate and private key in `Cert:\CurrentUser\My` untouched. The public certificate exported for installation is in the workspace `Temp` folder.
