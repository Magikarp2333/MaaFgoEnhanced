using System;
using System.Runtime.InteropServices;

// WinVerifyTrust returns a status code, unlike the localized text of SignTool.
// The caller checks the embedded certificate against the project's DER file.
public static class MaaFgoAuthenticode
{
    [StructLayout(LayoutKind.Sequential)]
    private struct FileInfo
    {
        public uint Size;
        public IntPtr Path, Handle, KnownSubject;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct TrustData
    {
        public uint Size;
        public IntPtr PolicyCallbackData, SipClientData;
        public uint UIChoice, RevocationChecks, UnionChoice;
        public IntPtr File;
        public uint StateAction;
        public IntPtr StateData, URL;
        public uint ProviderFlags, UIContext;
        public IntPtr SignatureSettings;
    }

    [DllImport("wintrust.dll", ExactSpelling = true)]
    private static extern uint WinVerifyTrust(IntPtr window, ref Guid action, ref TrustData data);

    public static bool CheckImage(string path)
    {
        Guid action = new Guid("00AAC56B-CD44-11D0-8CC2-00C04FC295EE");
        FileInfo file = new FileInfo {
            Size = (uint)Marshal.SizeOf<FileInfo>(),
            Path = Marshal.StringToCoTaskMemUni(path)
        };
        TrustData data = new TrustData {
            Size = (uint)Marshal.SizeOf<TrustData>(),
            UIChoice = 2, // WTD_UI_NONE
            UnionChoice = 1, // WTD_CHOICE_FILE
            File = Marshal.AllocCoTaskMem((int)file.Size),
            ProviderFlags = 0x1010 // WTD_CACHE_ONLY_URL_RETRIEVAL | WTD_REVOCATION_CHECK_NONE
        };
        try {
            Marshal.StructureToPtr(file, data.File, false);
            uint status = WinVerifyTrust(new IntPtr(-1), ref action, ref data);
            return status == 0 || status == 0x800B0109;
        } finally {
            Marshal.FreeCoTaskMem(data.File);
            Marshal.FreeCoTaskMem(file.Path);
        }
    }
}
