$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot
Add-Type -AssemblyName System.Speech
$voice = New-Object System.Speech.Synthesis.SpeechSynthesizer
$format = New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)
$say = New-Object System.Speech.Synthesis.PromptBuilder
$say.AppendText("Um, so tell Priya the treasury report is due on Tuesday. No wait, Wednesday.")
$say.AppendBreak([TimeSpan]::FromMilliseconds(1000))
$say.AppendText("We need three things. First, the F X rates. Second, the A P I usage report. Third, the core forty two invoice.")
try {
 $voice.SetOutputToWaveFile("$PSScriptRoot\sample.wav",$format)
 $voice.Speak($say)
} finally { $voice.Dispose() }
python -X utf8 live.py
exit $LASTEXITCODE
