# Kweet-kee

Kweet-kee is a Windows desktop app for running a translation bureau’s receipt workflow. It creates multi-service receipts, tracks cash and card payments, prints PDFs, and records changes and debt settlements.

## Try the demo

On first launch, select **English** or **Russian**, then choose **Open demo**. Two fictional receipts are ready to explore. Look up receipt 1 in **Receipts**, or open **Debts** to pay part or all of its balance. The demo writes PDFs to its own folder and skips sending jobs to a printer.

![Outstanding receipts in the English demo](demo-preview.png)

Choose **Set up my office** on first run to start an empty office. **Settings** is also available in the status bar. To switch languages later, open **Settings → Company → Interface language**, save, and reopen the app.

## Make it yours

- Set the company name, subtitle, logo, branch contact lines, active branch, and manager.
- Set the receipt title, currency label, footer text, printer, output folder, and one or two copies per A4 sheet. Choose whether to print the client's phone, comment, and due date. You can choose the starting receipt number for local storage and disable the Russian phone mask.
- Set service names and define which services use language fields. The local references editor accepts price lists, language groups, and office working calendars in JSON. The demo has examples in each section. Reusable service and due-date presets are editable in the receipt form.
- Use local SQLite storage or enter IDs for your own Google Sheets and provide a Google service-account key file. CRM notifications are optional in Sheets mode and use a separate configuration file.

Local and demo databases live in separate subfolders of `%LOCALAPPDATA%\Kweet-kee-Standalone`. The language setting applies to all storage modes. Customer records, custom service names, and spreadsheet column names keep their original wording.

### Google Sheets setup

Create or select your own spreadsheet, share it with your service account, and set its ID for the current year. Give access only to a spreadsheet you intend to use with the app. Keep the service-account key outside the project. The app stores a pointer to your local key file.

From source, `python setup_book.py` previews the expected worksheet setup. Run `python setup_book.py --apply` to create and style the required tabs in your configured book. Put price, language and calendar rows in the corresponding reference sheets. The optional CRM file follows the structure in `examples/crm.example.json` and is used only with a compatible HTTPS endpoint.

## Run from source on Windows

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe main.py
```

To build an installer, install Inno Setup 6 and PyInstaller 6.22.3, then run:

```powershell
.\.venv\Scripts\python.exe -m pip install pyinstaller==6.22.3
.\build-installer.ps1 -Python .\.venv\Scripts\python.exe
```

The installer is written to `dist\Kweet-kee-Demo-Setup-1.1.0-x64.exe`.
