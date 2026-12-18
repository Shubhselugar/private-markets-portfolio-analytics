Attribute VB_Name = "modConsolidateLedgers"
'===========================================================================================
' PIP Analytics - Stage 0: Excel-native ledger consolidation
'
' Loops through every CF_Ledger_*.xlsx workbook in a folder and every sheet inside it,
' auto-detects the header row (the three source-system layouts put it on row 1, 3 or 4),
' maps the source columns onto one canonical schema using a synonym dictionary, cleans
' amounts ("(1,234.50)" -> -1234.5, "1,234" -> 1234), normalises Dr/Cr signs, drops blank,
' "Total" and "Pending/TBD" rows, and writes one consolidated table with full lineage
' (source file, sheet, row) plus a processing log.
'
' Output: <folder>\..\..\staging\VBA_Consolidated_Ledger.xlsx
'         sheets "Consolidated" and "Log"
'
' The Python ETL (etl/extract.py) can consume this file directly with:
'         python -m etl.run_pipeline --ledger-source vba
'
' How to run: Excel > Alt+F11 > File > Import File... > select this .bas
'             then run ConsolidateLedgers (Alt+F8). Pick the raw\cashflows folder.
'===========================================================================================
Option Explicit

Private Const MAX_HEADER_SCAN As Long = 15
Private Const OUT_COLS As Long = 11

Private Type ColMap
    DateCol As Long
    NameCol As Long
    TypeCol As Long
    AmtCol As Long
    CcyCol As Long
    DrCrCol As Long
    UsdCol As Long
End Type

Public Sub ConsolidateLedgers()
    Dim folder As String, f As String, outPath As String
    Dim wbOut As Workbook, wsOut As Worksheet, wsLog As Worksheet
    Dim wbSrc As Workbook, ws As Worksheet
    Dim outRow As Long, logRow As Long, nFiles As Long, nSheets As Long
    Dim t0 As Double

    folder = PickFolder()
    If Len(folder) = 0 Then Exit Sub
    If Right$(folder, 1) <> Application.PathSeparator Then folder = folder & Application.PathSeparator

    t0 = Timer
    With Application
        .ScreenUpdating = False
        .DisplayAlerts = False
        .EnableEvents = False
        .Calculation = xlCalculationManual
    End With
    On Error GoTo Fail

    Set wbOut = Workbooks.Add(xlWBATWorksheet)
    Set wsOut = wbOut.Worksheets(1): wsOut.Name = "Consolidated"
    Set wsLog = wbOut.Worksheets.Add(After:=wsOut): wsLog.Name = "Log"

    wsOut.Range("A1").Resize(1, OUT_COLS).Value = Array("value_date", "investment_name", "txn_type_raw", _
        "amount_local", "currency", "drcr", "amount_usd_src", "source_file", "source_sheet", "source_row", "layout")
    wsLog.Range("A1").Resize(1, 7).Value = Array("file", "sheet", "header_row", "rows_read", _
        "rows_written", "rows_skipped", "note")
    outRow = 2: logRow = 2

    f = Dir(folder & "CF_Ledger_*.xlsx")
    Do While Len(f) > 0
        Set wbSrc = Workbooks.Open(folder & f, ReadOnly:=True, UpdateLinks:=0)
        nFiles = nFiles + 1
        For Each ws In wbSrc.Worksheets
            ProcessSheet ws, f, wsOut, wsLog, outRow, logRow
            nSheets = nSheets + 1
        Next ws
        wbSrc.Close SaveChanges:=False
        If nFiles Mod 10 = 0 Then Application.StatusBar = "Consolidated " & nFiles & " files, " & (outRow - 2) & " rows..."
        DoEvents
        f = Dir()
    Loop

    ' typed columns + table formatting
    With wsOut
        .Columns("A").NumberFormat = "yyyy-mm-dd"
        .Columns("D").NumberFormat = "#,##0.00;(#,##0.00)"
        .Columns("G").NumberFormat = "#,##0.00;(#,##0.00)"
        .ListObjects.Add(xlSrcRange, .Range("A1").CurrentRegion, , xlYes).Name = "tblLedger"
        .Columns.AutoFit
    End With
    wsLog.Cells(logRow + 1, 1).Value = "SUMMARY"
    wsLog.Cells(logRow + 1, 2).Value = nFiles & " files / " & nSheets & " sheets / " & (outRow - 2) & _
        " rows in " & Format(Timer - t0, "0.0") & "s"

    outPath = folder & ".." & Application.PathSeparator & ".." & Application.PathSeparator & "staging"
    If Len(Dir(outPath, vbDirectory)) = 0 Then MkDir outPath
    wbOut.SaveAs outPath & Application.PathSeparator & "VBA_Consolidated_Ledger.xlsx", xlOpenXMLWorkbook
    MsgBox "Done: " & nFiles & " files, " & (outRow - 2) & " rows consolidated.", vbInformation

Cleanup:
    With Application
        .StatusBar = False
        .ScreenUpdating = True
        .DisplayAlerts = True
        .EnableEvents = True
        .Calculation = xlCalculationAutomatic
    End With
    Exit Sub
Fail:
    MsgBox "Error " & Err.Number & ": " & Err.Description, vbCritical
    Resume Cleanup
End Sub

Private Sub ProcessSheet(ws As Worksheet, fileName As String, wsOut As Worksheet, wsLog As Worksheet, _
                         ByRef outRow As Long, ByRef logRow As Long)
    Dim data As Variant, hdr As Long, cm As ColMap, layout As String
    Dim r As Long, nRead As Long, nWritten As Long, nSkip As Long
    Dim nm As String, amt As Variant, buf() As Variant, k As Long

    If Application.WorksheetFunction.CountA(ws.UsedRange) = 0 Then Exit Sub
    data = ws.UsedRange.Value                ' one read into memory - much faster than cell loops
    If Not IsArray(data) Then Exit Sub

    hdr = FindHeaderRow(data, cm, layout)
    If hdr = 0 Then
        LogLine wsLog, logRow, fileName, ws.Name, 0, 0, 0, 0, "no header found"
        Exit Sub
    End If

    ReDim buf(1 To UBound(data, 1), 1 To OUT_COLS)
    For r = hdr + 1 To UBound(data, 1)
        nRead = nRead + 1
        nm = Trim$(CStr(Nz(data(r, cm.NameCol))))
        If cm.DateCol > 0 Then
            If LCase$(Trim$(CStr(Nz(data(r, cm.DateCol))))) = "total" Then nm = "Total"
        End If
        amt = CleanAmount(data(r, cm.AmtCol))
        If Len(nm) = 0 Or LCase$(nm) = "total" Or IsEmpty(amt) Then
            nSkip = nSkip + 1
        Else
            k = k + 1
            buf(k, 1) = ParseDate(data(r, cm.DateCol))
            buf(k, 2) = nm
            buf(k, 3) = Trim$(CStr(Nz(data(r, cm.TypeCol))))
            If cm.DrCrCol > 0 Then
                If UCase$(Trim$(CStr(Nz(data(r, cm.DrCrCol))))) = "DR" Then amt = -Abs(amt) Else amt = Abs(amt)
                buf(k, 6) = data(r, cm.DrCrCol)
            End If
            buf(k, 4) = amt
            If cm.CcyCol > 0 Then buf(k, 5) = Nz(data(r, cm.CcyCol))
            If cm.UsdCol > 0 Then buf(k, 7) = CleanAmount(data(r, cm.UsdCol))
            buf(k, 8) = fileName: buf(k, 9) = ws.Name: buf(k, 10) = r + ws.UsedRange.Row - 1
            buf(k, 11) = layout
            nWritten = nWritten + 1
        End If
    Next r
    If k > 0 Then
        wsOut.Cells(outRow, 1).Resize(k, OUT_COLS).Value = SliceRows(buf, k)
        outRow = outRow + k
    End If
    LogLine wsLog, logRow, fileName, ws.Name, hdr, nRead, nWritten, nSkip, layout
End Sub

' Scan the first rows for a header; map columns through a synonym list.
Private Function FindHeaderRow(data As Variant, ByRef cm As ColMap, ByRef layout As String) As Long
    Dim r As Long, c As Long, v As String, hits As Long
    For r = 1 To Application.Min(MAX_HEADER_SCAN, UBound(data, 1))
        Dim tmp As ColMap: tmp = cm: hits = 0
        tmp.DateCol = 0: tmp.NameCol = 0: tmp.TypeCol = 0: tmp.AmtCol = 0
        tmp.CcyCol = 0: tmp.DrCrCol = 0: tmp.UsdCol = 0
        For c = 1 To UBound(data, 2)
            v = LCase$(Trim$(CStr(Nz(data(r, c)))))
            Select Case v
                Case "date", "txn dt", "value date", "transaction date": tmp.DateCol = c: hits = hits + 1
                Case "investment", "fund", "investment name", "security description": tmp.NameCol = c: hits = hits + 1
                Case "transaction type", "type", "activity": tmp.TypeCol = c: hits = hits + 1
                Case "amount", "amt (local)", "local amount": tmp.AmtCol = c: hits = hits + 1
                Case "currency", "ccy", "local ccy": tmp.CcyCol = c
                Case "dr/cr": tmp.DrCrCol = c
                Case "base amount (usd)": tmp.UsdCol = c
            End Select
        Next c
        If hits >= 4 Then
            cm = tmp
            If tmp.DrCrCol > 0 Then
                layout = "Layout B"
            ElseIf tmp.UsdCol > 0 Then
                layout = "Layout C"
            Else
                layout = "Layout A"
            End If
            FindHeaderRow = r
            Exit Function
        End If
    Next r
    FindHeaderRow = 0
End Function

' "(1,234.50)" -> -1234.5 ; "USD 1,234" -> 1234 ; "TBD"/"n/a"/"" -> Empty
Private Function CleanAmount(v As Variant) As Variant
    Dim s As String, neg As Boolean
    If IsError(v) Or IsEmpty(v) Then Exit Function
    If IsNumeric(v) And VarType(v) <> vbString Then CleanAmount = CDbl(v): Exit Function
    s = Trim$(CStr(v))
    If Len(s) = 0 Then Exit Function
    If Left$(s, 1) = "(" And Right$(s, 1) = ")" Then neg = True: s = Mid$(s, 2, Len(s) - 2)
    s = Replace(Replace(Replace(s, ",", ""), "USD", ""), " ", "")
    If Not IsNumeric(s) Then Exit Function
    CleanAmount = IIf(neg, -1, 1) * CDbl(Val(s))
End Function

' Handles real dates, yyyymmdd, dd/mm/yyyy, yyyy-mm-dd and "Mon dd, yyyy".
Private Function ParseDate(v As Variant) As Variant
    Dim s As String, p() As String
    If IsDate(v) And VarType(v) = vbDate Then ParseDate = CDate(v): Exit Function
    s = Trim$(CStr(Nz(v)))
    If Len(s) = 8 And IsNumeric(s) Then
        ParseDate = DateSerial(CInt(Left$(s, 4)), CInt(Mid$(s, 5, 2)), CInt(Right$(s, 2))): Exit Function
    End If
    If s Like "##/##/####" Then
        p = Split(s, "/")
        ParseDate = DateSerial(CInt(p(2)), CInt(p(1)), CInt(p(0))): Exit Function   ' dd/mm/yyyy
    End If
    If s Like "####-##-##" Then
        p = Split(s, "-")
        ParseDate = DateSerial(CInt(p(0)), CInt(p(1)), CInt(p(2))): Exit Function
    End If
    If IsDate(s) Then ParseDate = CDate(s) Else ParseDate = s   ' leave unparsed text for ETL to flag
End Function

Private Function SliceRows(buf As Variant, n As Long) As Variant
    Dim out() As Variant, r As Long, c As Long
    ReDim out(1 To n, 1 To OUT_COLS)
    For r = 1 To n
        For c = 1 To OUT_COLS
            out(r, c) = buf(r, c)
        Next c
    Next r
    SliceRows = out
End Function

Private Sub LogLine(wsLog As Worksheet, ByRef logRow As Long, f As String, sh As String, hdr As Long, _
                    nRead As Long, nW As Long, nS As Long, note As String)
    wsLog.Cells(logRow, 1).Resize(1, 7).Value = Array(f, sh, hdr, nRead, nW, nS, note)
    logRow = logRow + 1
End Sub

Private Function Nz(v As Variant) As Variant
    If IsError(v) Or IsNull(v) Or IsEmpty(v) Then Nz = "" Else Nz = v
End Function

Private Function PickFolder() As String
    With Application.FileDialog(msoFileDialogFolderPicker)
        .Title = "Select the raw\cashflows folder"
        If .Show = -1 Then PickFolder = .SelectedItems(1)
    End With
End Function
