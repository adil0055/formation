# Formation test fixture: a plain WinForms window with every control type the
# agents need to handle. Native Win32 controls, so UI Automation sees all of it.
#   powershell -NoProfile -ExecutionPolicy Bypass -File fixture_app.ps1 -Title "Fixture A"
param(
    [string]$Title = "Formation Fixture",
    [int]$X = 80,
    [int]$Y = 80
)

Add-Type -AssemblyName System.Windows.Forms
Add-Type -AssemblyName System.Drawing
[System.Windows.Forms.Application]::EnableVisualStyles()

$form = New-Object System.Windows.Forms.Form
$form.Text = $Title
$form.StartPosition = "Manual"
$form.Location = New-Object System.Drawing.Point($X, $Y)
$form.Size = New-Object System.Drawing.Size(460, 520)
$form.ShowInTaskbar = $true

function Add-Control($ctrl, $name, $x, $y, $w, $h) {
    $ctrl.Name = $name
    $ctrl.Location = New-Object System.Drawing.Point($x, $y)
    $ctrl.Size = New-Object System.Drawing.Size($w, $h)
    $form.Controls.Add($ctrl)
    return $ctrl
}

$lblName = Add-Control (New-Object System.Windows.Forms.Label) "nameLabel" 16 16 120 20
$lblName.Text = "Name"
$nameBox = Add-Control (New-Object System.Windows.Forms.TextBox) "nameBox" 140 14 280 24
$nameBox.AccessibleName = "Name"

$lblNotes = Add-Control (New-Object System.Windows.Forms.Label) "notesLabel" 16 50 120 20
$lblNotes.Text = "Notes"
$notesBox = Add-Control (New-Object System.Windows.Forms.TextBox) "notesBox" 140 48 280 90
$notesBox.Multiline = $true
$notesBox.AccessibleName = "Notes"

$subscribe = Add-Control (New-Object System.Windows.Forms.CheckBox) "subscribeBox" 140 146 200 24
$subscribe.Text = "Subscribe to updates"

$lblColor = Add-Control (New-Object System.Windows.Forms.Label) "colorLabel" 16 182 120 20
$lblColor.Text = "Color"
$color = Add-Control (New-Object System.Windows.Forms.ComboBox) "colorBox" 140 180 160 24
$color.DropDownStyle = "DropDownList"
$color.AccessibleName = "Color"
[void]$color.Items.AddRange(@("Red", "Green", "Blue"))

$lblFruit = Add-Control (New-Object System.Windows.Forms.Label) "fruitLabel" 16 216 120 20
$lblFruit.Text = "Fruit"
$fruit = Add-Control (New-Object System.Windows.Forms.ListBox) "fruitList" 140 214 160 64
$fruit.AccessibleName = "Fruit"
[void]$fruit.Items.AddRange(@("Apple", "Banana", "Cherry"))

$lblPass = Add-Control (New-Object System.Windows.Forms.Label) "passwordLabel" 16 290 120 20
$lblPass.Text = "Password"
$password = Add-Control (New-Object System.Windows.Forms.TextBox) "passwordBox" 140 288 200 24
$password.UseSystemPasswordChar = $true
$password.AccessibleName = "Password"

$submit = Add-Control (New-Object System.Windows.Forms.Button) "submitButton" 140 326 120 30
$submit.Text = "Submit"

$danger = Add-Control (New-Object System.Windows.Forms.Button) "deleteButton" 270 326 150 30
$danger.Text = "Delete everything"

$status = Add-Control (New-Object System.Windows.Forms.Label) "statusLabel" 16 372 420 60
$status.Text = "Status: idle"

$submit.Add_Click({
    $parts = @(
        "name=" + $nameBox.Text,
        "subscribe=" + $subscribe.Checked,
        "color=" + $color.SelectedItem,
        "fruit=" + $fruit.SelectedItem,
        "notes=" + ($notesBox.Text -replace "`r`n", "|")
    )
    $status.Text = "Submitted: " + ($parts -join "; ")
})
$danger.Add_Click({ $status.Text = "DELETED" })

[void]$form.ShowDialog()
