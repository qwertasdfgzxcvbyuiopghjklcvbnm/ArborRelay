using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.IO;
using Microsoft.Win32.SafeHandles;
using System.Linq;
using System.Runtime.InteropServices;
using System.Security.Cryptography;
using System.Security.AccessControl;
using System.Security.Principal;
using System.Text;
using System.Text.RegularExpressions;
using System.Threading;
using System.Web.Script.Serialization;
using System.Windows.Forms;
using System.Windows.Automation;

internal static class CredentialBroker
{
    private static readonly JavaScriptSerializer Json = new JavaScriptSerializer();
    private const int RequestLifetimeSeconds = 90;
    // Path overrides are trusted only inside the explicit isolated self-test.
    private static bool SelfTestMode;
    // Injectable only inside --self-test; production always calls Windows DPAPI.
    private static bool SimulateDpapiUnavailableForSelfTest;
    private const uint GenericRead = 0x80000000;
    private const uint GenericWrite = 0x40000000;
    private const uint FileReadAttributes = 0x00000080;
    private const uint FileShareRead = 0x00000001;
    private const uint OpenExisting = 3;
    private const uint OpenAlways = 4;
    private const uint FileFlagOpenReparsePoint = 0x00200000;

    [STAThread]
    private static int Main(string[] args)
    {
        try
        {
            if (args.Length == 1 && args[0] == "--self-test") return SelfTest();
            if (args.Length >= 1 && args[0] == "request")
            {
                string service = Option(args, "--service") ?? "";
                string purpose = Required(args, "--purpose");
                string title = Option(args, "--target-title") ?? "";
                string account = Option(args, "--account") ?? "";
                string url = Option(args, "--url") ?? "";
                string software = Option(args, "--software") ?? "";
                if (string.IsNullOrEmpty(service) && string.IsNullOrEmpty(url) && string.IsNullOrEmpty(software)) throw new InvalidOperationException("请提供 --service、--url 或 --software 中至少一项");
                string requestId = CreateRequest(service, account, purpose, title, url, software);
                WriteResult(new { ok = true, requestId, service, url, software, expiresInSeconds = RequestLifetimeSeconds, secretReturnedToAgent = false, submitted = false });
                return 0;
            }
            if (args.Length >= 1 && args[0] == "fill")
            {
                string requestId = Required(args, "--request-id");
                FillRequest(requestId);
                WriteResult(new { ok = true, filled = true, submitted = false, secretReturnedToAgent = false });
                return 0;
            }
            if (args.Length >= 1 && args[0] == "migrate")
            {
                if (!HasFlag(args, "--confirm"))
                    throw new InvalidOperationException("凭据迁移必须由用户显式确认：migrate --confirm [--replace] [--retire-plaintext]");
                bool replaceExisting = HasFlag(args, "--replace");
                bool retirePlaintext = HasFlag(args, "--retire-plaintext");
                if (!ConfirmMigration(replaceExisting, retirePlaintext))
                    throw new InvalidOperationException("用户未在本机确认凭据迁移；未更改凭据文件");
                MigrationResult result = MigrateLegacyAccounts(
                    replaceExisting,
                    retirePlaintext
                );
                WriteResult(new {
                    ok = true,
                    migrated = true,
                    accountCount = result.accountCount,
                    backupCreated = result.backupCreated,
                    backupFile = result.backupFile,
                    plaintextRetired = result.plaintextRetired,
                    plaintextSourceRetained = !result.plaintextRetired
                });
                return 0;
            }
            throw new InvalidOperationException("用法：request --service 服务名 --purpose 用途 --target-title 窗口标题 [--account 账号别名]；fill --request-id 请求编号；migrate --confirm [--replace] [--retire-plaintext]；--self-test");
        }
        catch (Exception error)
        {
            WriteResult(new { ok = false, error = SafeErrorMessage(error), secretReturnedToAgent = false });
            return 2;
        }
    }

    private static bool ConfirmMigration(bool replaceExisting, bool retirePlaintext)
    {
        if (!Environment.UserInteractive) return false;
        string message = "ArborRelay 凭据迁移将读取本机明文 accounts.json，并在当前 Windows 用户 DPAPI 保护后写入 accounts.dpapi.json。\n\n"
            + (replaceExisting
                ? "现有 DPAPI 存储将先创建密文备份，再替换。\n"
                : "若 DPAPI 存储已存在，迁移将拒绝覆盖。\n")
            + (retirePlaintext
                ? "验证成功后将尝试覆盖并删除明文源。SSD、云同步、快照和备份仍可能保留副本。\n"
                : "明文源将保留，Broker 正常请求不会读取它。\n")
            + "\n请确认你已自行完成需要的备份，并理解此操作。";
        return MessageBox.Show(
            message, "ArborRelay — 确认凭据迁移",
            MessageBoxButtons.OKCancel, MessageBoxIcon.Warning, MessageBoxDefaultButton.Button2
        ) == DialogResult.OK;
    }

    private static bool HasFlag(string[] args, string name)
    {
        return args != null && args.Any(item => string.Equals(item, name, StringComparison.Ordinal));
    }

    private static string Required(string[] args, string name)
    {
        string value = Option(args, name);
        if (string.IsNullOrWhiteSpace(value)) throw new InvalidOperationException("缺少参数：" + name);
        return value;
    }

    private static string Option(string[] args, string name)
    {
        for (int index = 1; index < args.Length - 1; index++) if (args[index] == name) return args[index + 1];
        return null;
    }

    private static string WorkspaceRoot()
    {
        string configured = Environment.GetEnvironmentVariable("WORKSPACE_ROOT");
        if (!string.IsNullOrEmpty(configured)) return Path.GetFullPath(configured);
        DirectoryInfo current = new DirectoryInfo(Directory.GetCurrentDirectory());
        while (current != null)
        {
            if (File.Exists(Path.Combine(current.FullName, ".governance", "config.json"))) return current.FullName;
            current = current.Parent;
        }
        return Directory.GetCurrentDirectory();
    }

    private static string ProductionAccountsFile()
    {
        return Path.Combine(WorkspaceRoot(), ".governance", "accounts", "accounts.dpapi.json");
    }

    private static string ProductionLegacyAccountsFile()
    {
        return Path.Combine(WorkspaceRoot(), ".governance", "accounts", "accounts.json");
    }

    private static string ProductionPolicyFile()
    {
        return Path.Combine(WorkspaceRoot(), ".governance", "accounts", "credential-policy.json");
    }

    private static string ProductionStateRoot()
    {
        return Path.Combine(WorkspaceRoot(), ".governance", "state", "credential-broker");
    }

    // Production reads only the DPAPI envelope. The plaintext file is consulted
    // solely by the explicit, user-confirmed migration command.
    private static string AccountsFile()
    {
        return SelfTestMode
            ? (Environment.GetEnvironmentVariable("ARBORRELAY_ACCOUNTS") ?? ProductionAccountsFile())
            : ProductionAccountsFile();
    }

    private static string LegacyAccountsFile()
    {
        return SelfTestMode
            ? (Environment.GetEnvironmentVariable("ARBORRELAY_LEGACY_ACCOUNTS") ?? ProductionLegacyAccountsFile())
            : ProductionLegacyAccountsFile();
    }

    private static string PolicyFile()
    {
        return SelfTestMode
            ? (Environment.GetEnvironmentVariable("ARBORRELAY_CREDENTIAL_POLICY") ?? ProductionPolicyFile())
            : ProductionPolicyFile();
    }

    private static string StateRoot()
    {
        return SelfTestMode
            ? (Environment.GetEnvironmentVariable("ARBORRELAY_BROKER_STATE") ?? ProductionStateRoot())
            : ProductionStateRoot();
    }

    private static bool IsPathWithin(string root, string path)
    {
        string fullRoot = Path.GetFullPath(root).TrimEnd(Path.DirectorySeparatorChar, Path.AltDirectorySeparatorChar);
        string fullPath = Path.GetFullPath(path);
        return string.Equals(fullRoot, fullPath, StringComparison.OrdinalIgnoreCase)
            || fullPath.StartsWith(fullRoot + Path.DirectorySeparatorChar, StringComparison.OrdinalIgnoreCase)
            || fullPath.StartsWith(fullRoot + Path.AltDirectorySeparatorChar, StringComparison.OrdinalIgnoreCase);
    }

    private static void EnsureNoReparsePath(string path, string allowedRoot)
    {
        if (!IsPathWithin(allowedRoot, path))
            throw new InvalidOperationException("凭据守卫拒绝访问沙箱范围之外的路径");
        EnsureNoReparsePath(path);
    }

    private static void EnsureNoReparsePath(string path)
    {
        string fullPath = Path.GetFullPath(path);
        string current = fullPath;
        string filesystemRoot = Path.GetPathRoot(fullPath);
        while (!string.IsNullOrEmpty(current))
        {
            try
            {
                FileAttributes attributes = File.GetAttributes(current);
                if ((attributes & FileAttributes.ReparsePoint) != 0)
                    throw new InvalidOperationException("凭据守卫拒绝通过符号链接或重解析点访问文件");
            }
            catch (FileNotFoundException) { }
            catch (DirectoryNotFoundException) { }
            if (string.Equals(current, filesystemRoot, StringComparison.OrdinalIgnoreCase)) break;
            string parent = Path.GetDirectoryName(current);
            if (string.IsNullOrEmpty(parent) || string.Equals(parent, current, StringComparison.OrdinalIgnoreCase)) break;
            current = parent;
        }
        EnsureNoHardLinks(fullPath);
    }

    private static void EnsureSafeFileHandle(SafeFileHandle handle)
    {
        ByHandleFileInformation information;
        if (!GetFileInformationByHandle(handle, out information))
            throw new InvalidOperationException("无法验证凭据文件的链接状态");
        if ((information.FileAttributes & (uint)FileAttributes.ReparsePoint) != 0)
            throw new InvalidOperationException("凭据守卫拒绝通过符号链接或重解析点访问文件");
        if (information.NumberOfLinks > 1)
            throw new InvalidOperationException("凭据守卫拒绝使用存在硬链接别名的文件");
    }

    private static SafeFileHandle OpenFileHandle(string path, uint desiredAccess, uint creationDisposition)
    {
        SafeFileHandle handle = CreateFile(
            path, desiredAccess, FileShareRead, IntPtr.Zero,
            creationDisposition, FileFlagOpenReparsePoint, IntPtr.Zero
        );
        if (handle == null || handle.IsInvalid)
        {
            if (handle != null) handle.Dispose();
            throw new IOException("无法安全打开凭据守卫文件");
        }
        try
        {
            EnsureSafeFileHandle(handle);
            return handle;
        }
        catch
        {
            handle.Dispose();
            throw;
        }
    }

    private static void EnsureNoHardLinks(string path)
    {
        if (!File.Exists(path)) return;
        using (SafeFileHandle handle = OpenFileHandle(path, GenericRead, OpenExisting))
            EnsureSafeFileHandle(handle);
    }

    private static string ReadSafeText(string path)
    {
        EnsureNoReparsePath(path);
        SafeFileHandle handle = OpenFileHandle(path, GenericRead, OpenExisting);
        using (FileStream stream = new FileStream(handle, FileAccess.Read))
        using (StreamReader reader = new StreamReader(stream, Encoding.UTF8, true))
            return reader.ReadToEnd();
    }

    private static byte[] ReadSafeBytes(string path)
    {
        EnsureNoReparsePath(path);
        SafeFileHandle handle = OpenFileHandle(path, GenericRead, OpenExisting);
        using (FileStream stream = new FileStream(handle, FileAccess.Read))
        using (MemoryStream copy = new MemoryStream())
        {
            stream.CopyTo(copy);
            return copy.ToArray();
        }
    }

    private static SecurityIdentifier CurrentUserSid()
    {
        SecurityIdentifier sid = WindowsIdentity.GetCurrent().User;
        if (sid == null) throw new InvalidOperationException("无法确认当前 Windows 用户身份，拒绝访问凭据");
        return sid;
    }

    private static SecurityIdentifier SystemSid()
    {
        return new SecurityIdentifier(WellKnownSidType.LocalSystemSid, null);
    }

    private static void RemoveAllAccessRules(FileSystemSecurity security)
    {
        AuthorizationRuleCollection rules = security.GetAccessRules(true, true, typeof(SecurityIdentifier));
        foreach (FileSystemAccessRule rule in rules)
            security.RemoveAccessRuleAll(rule);
    }

    private static void VerifyPrivateAcl(FileSystemSecurity security)
    {
        SecurityIdentifier current = CurrentUserSid();
        SecurityIdentifier system = SystemSid();
        AuthorizationRuleCollection rules = security.GetAccessRules(true, true, typeof(SecurityIdentifier));
        int expectedRules = current.Equals(system) ? 1 : 2;
        if (rules.Count != expectedRules)
            throw new InvalidOperationException("凭据文件 ACL 不符合仅当前用户和 SYSTEM 可访问的要求");
        bool currentAllowed = false;
        bool systemAllowed = false;
        foreach (FileSystemAccessRule rule in rules)
        {
            if (rule.AccessControlType != AccessControlType.Allow
                || (rule.FileSystemRights & FileSystemRights.FullControl) != FileSystemRights.FullControl)
                throw new InvalidOperationException("凭据文件 ACL 存在非预期权限，拒绝访问");
            if (rule.IdentityReference.Equals(current))
            {
                currentAllowed = true;
                if (current.Equals(system)) systemAllowed = true;
            }
            else if (rule.IdentityReference.Equals(system)) systemAllowed = true;
            else throw new InvalidOperationException("凭据文件 ACL 包含非授权主体，拒绝访问");
        }
        if (!currentAllowed || !systemAllowed)
            throw new InvalidOperationException("凭据文件 ACL 缺少当前用户或 SYSTEM 权限，拒绝访问");
    }

    private static void EnsurePrivateDirectoryAcl(string path)
    {
        Directory.CreateDirectory(path);
        EnsureNoReparsePath(path);
        DirectoryInfo directory = new DirectoryInfo(path);
        DirectorySecurity security = directory.GetAccessControl(AccessControlSections.Access);
        security.SetAccessRuleProtection(true, false);
        RemoveAllAccessRules(security);
        SecurityIdentifier current = CurrentUserSid();
        SecurityIdentifier system = SystemSid();
        const FileSystemRights rights = FileSystemRights.FullControl;
        const InheritanceFlags inheritance = InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit;
        security.AddAccessRule(new FileSystemAccessRule(current, rights, inheritance, PropagationFlags.None, AccessControlType.Allow));
        if (!current.Equals(system))
            security.AddAccessRule(new FileSystemAccessRule(system, rights, inheritance, PropagationFlags.None, AccessControlType.Allow));
        directory.SetAccessControl(security);
        EnsureNoReparsePath(path);
        VerifyPrivateAcl(directory.GetAccessControl(AccessControlSections.Access));
    }

    private static void EnsurePrivateFileAcl(string path)
    {
        EnsureNoReparsePath(path);
        FileInfo file = new FileInfo(path);
        FileSecurity security = file.GetAccessControl(AccessControlSections.Access);
        security.SetAccessRuleProtection(true, false);
        RemoveAllAccessRules(security);
        SecurityIdentifier current = CurrentUserSid();
        SecurityIdentifier system = SystemSid();
        security.AddAccessRule(new FileSystemAccessRule(current, FileSystemRights.FullControl, AccessControlType.Allow));
        if (!current.Equals(system))
            security.AddAccessRule(new FileSystemAccessRule(system, FileSystemRights.FullControl, AccessControlType.Allow));
        file.SetAccessControl(security);
        EnsureNoReparsePath(path);
        VerifyPrivateAcl(file.GetAccessControl(AccessControlSections.Access));
    }

    private static AccountEntry FindAccount(string service, string accountId, string url, string software)
    {
        string accountsPath = AccountsFile();
        EnsurePrivateDirectoryAcl(Path.GetDirectoryName(accountsPath));
        EnsureNoReparsePath(accountsPath);
        if (!File.Exists(accountsPath)) throw new InvalidOperationException("DPAPI 凭据存储不存在；请用户显式运行 migrate --confirm。不会读取或回退到明文 accounts.json");
        EnsurePrivateFileAcl(accountsPath);
        EncryptedAccountsFileData envelope = ReadEncryptedEnvelope(accountsPath);
        IEnumerable<EncryptedAccountEntry> matches = envelope.accounts;
        if (!string.IsNullOrEmpty(service)) matches = matches.Where(item => string.Equals(item.service, service, StringComparison.OrdinalIgnoreCase));
        if (!string.IsNullOrEmpty(accountId)) matches = matches.Where(item => string.Equals(item.id, accountId, StringComparison.OrdinalIgnoreCase));
        if (!string.IsNullOrEmpty(url)) matches = matches.Where(item => !string.IsNullOrEmpty(item.url) && UrlMatches(item.url, url));
        if (!string.IsNullOrEmpty(software)) matches = matches.Where(item => string.Equals(item.software, software, StringComparison.OrdinalIgnoreCase));
        List<EncryptedAccountEntry> selected = matches.ToList();
        if (selected.Count == 0) throw new InvalidOperationException("未找到对应网站或软件账号，请用户新增账号后再试");
        if (selected.Count > 1) throw new InvalidOperationException("匹配到多个账号，请用 --url、--software 或 --account 进一步指定");
        // Decrypt only the one selected account, and only the fields required for
        // local UI filling. Other Agents' accounts remain ciphertext in memory. 
        AccountEntry account = DecryptAccount(selected[0], false);
        if (string.IsNullOrEmpty(account.username) || string.IsNullOrEmpty(account.secret)) throw new InvalidOperationException("账号用户名或秘密为空，已拒绝");
        if (account.username.StartsWith("替换为") || account.secret.StartsWith("替换为") || (!string.IsNullOrEmpty(account.url) && account.url.Contains("请替换"))) throw new InvalidOperationException("账号仍是模板占位内容，请用户先编辑 accounts.json");
        return account;
    }

    private const int CredentialEnvelopeVersion = 1;
    private const string CredentialProtection = "DPAPI-CurrentUser";

    private static byte[] ProtectWithCurrentUserDpapi(byte[] plaintext, byte[] entropy)
    {
        if (SelfTestMode && SimulateDpapiUnavailableForSelfTest)
            throw new CryptographicException("Self-test simulated DPAPI unavailable");
        return ProtectedData.Protect(plaintext, entropy, DataProtectionScope.CurrentUser);
    }

    private static byte[] UnprotectWithCurrentUserDpapi(byte[] ciphertext, byte[] entropy)
    {
        if (SelfTestMode && SimulateDpapiUnavailableForSelfTest)
            throw new CryptographicException("Self-test simulated DPAPI unavailable");
        return ProtectedData.Unprotect(ciphertext, entropy, DataProtectionScope.CurrentUser);
    }

    private static byte[] CredentialEntropy(EncryptedAccountEntry account, string fieldName)
    {
        // BinaryWriter length-prefixes strings, avoiding delimiter ambiguity in
        // account metadata. Only non-secret metadata is included in this context.
        using (MemoryStream memory = new MemoryStream())
        using (BinaryWriter writer = new BinaryWriter(memory, Encoding.UTF8))
        {
            writer.Write("ArborRelay.CredentialBroker");
            writer.Write("credential-store-v1");
            writer.Write(CurrentUserSid().Value);
            writer.Write(account.id ?? "");
            writer.Write(account.service ?? "");
            writer.Write(account.url ?? "");
            writer.Write(account.software ?? "");
            writer.Write(account.secretType ?? "");
            writer.Write(fieldName ?? "");
            writer.Flush();
            byte[] context = memory.ToArray();
            try
            {
                using (SHA256 hash = SHA256.Create())
                    return hash.ComputeHash(context);
            }
            finally { Array.Clear(context, 0, context.Length); }
        }
    }

    private static string ProtectCredentialField(string value, EncryptedAccountEntry account, string fieldName)
    {
        const string prefix = "ArborRelayCredentialFieldV1:";
        byte[] prefixBytes = Encoding.UTF8.GetBytes(prefix);
        byte[] valueBytes = Encoding.UTF8.GetBytes(value ?? "");
        byte[] plain = new byte[prefixBytes.Length + valueBytes.Length];
        Buffer.BlockCopy(prefixBytes, 0, plain, 0, prefixBytes.Length);
        Buffer.BlockCopy(valueBytes, 0, plain, prefixBytes.Length, valueBytes.Length);
        byte[] entropy = CredentialEntropy(account, fieldName);
        byte[] cipher = null;
        try
        {
            cipher = ProtectWithCurrentUserDpapi(plain, entropy);
            return Convert.ToBase64String(cipher);
        }
        catch (CryptographicException)
        {
            throw new InvalidOperationException("Windows DPAPI 无法保护凭据字段，未写入明文或降级存储");
        }
        finally
        {
            Array.Clear(prefixBytes, 0, prefixBytes.Length);
            Array.Clear(valueBytes, 0, valueBytes.Length);
            Array.Clear(plain, 0, plain.Length);
            Array.Clear(entropy, 0, entropy.Length);
            if (cipher != null) Array.Clear(cipher, 0, cipher.Length);
        }
    }

    private static string UnprotectCredentialField(string protectedValue, EncryptedAccountEntry account, string fieldName)
    {
        if (string.IsNullOrWhiteSpace(protectedValue) || protectedValue.Length > 2 * 1024 * 1024)
            throw new InvalidOperationException("DPAPI 凭据字段缺失或超过安全读取上限");
        byte[] cipher = null;
        byte[] entropy = CredentialEntropy(account, fieldName);
        byte[] plain = null;
        char[] decoded = null;
        try
        {
            cipher = Convert.FromBase64String(protectedValue);
            plain = UnprotectWithCurrentUserDpapi(cipher, entropy);
            decoded = new UTF8Encoding(false, true).GetChars(plain);
            const string prefix = "ArborRelayCredentialFieldV1:";
            if (decoded.Length < prefix.Length)
                throw new InvalidOperationException("DPAPI 凭据字段 domain separation 标记不匹配");
            for (int index = 0; index < prefix.Length; index++)
                if (decoded[index] != prefix[index])
                    throw new InvalidOperationException("DPAPI 凭据字段 domain separation 标记不匹配");
            return new string(decoded, prefix.Length, decoded.Length - prefix.Length);
        }
        catch (Exception error)
        {
            if (error is OutOfMemoryException) throw;
            throw new InvalidOperationException("DPAPI 凭据解密或完整性校验失败；已拒绝明文回退");
        }
        finally
        {
            if (cipher != null) Array.Clear(cipher, 0, cipher.Length);
            Array.Clear(entropy, 0, entropy.Length);
            if (plain != null) Array.Clear(plain, 0, plain.Length);
            if (decoded != null) Array.Clear(decoded, 0, decoded.Length);
        }
    }

    private static EncryptedAccountsFileData EncryptAccounts(AccountsFileData plaintext)
    {
        if (plaintext == null || plaintext.accounts == null || plaintext.accounts.Count > 5000)
            throw new InvalidOperationException("明文账号源结构无效或账号数量超过上限");
        List<EncryptedAccountEntry> encrypted = new List<EncryptedAccountEntry>();
        HashSet<string> ids = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (AccountEntry account in plaintext.accounts)
        {
            if (account == null || string.IsNullOrWhiteSpace(account.id)
                || string.IsNullOrWhiteSpace(account.service) || !ids.Add(account.id))
                throw new InvalidOperationException("账号记录缺少唯一 ID 或服务名称，迁移已拒绝");
            EncryptedAccountEntry item = new EncryptedAccountEntry {
                id = account.id, service = account.service, url = account.url ?? "",
                software = account.software ?? "", secretType = account.secretType ?? ""
            };
            item.usernameProtected = ProtectCredentialField(account.username ?? "", item, "username");
            item.secretProtected = ProtectCredentialField(account.secret ?? "", item, "secret");
            item.notesProtected = ProtectCredentialField(account.notes ?? "", item, "notes");
            encrypted.Add(item);
        }
        return new EncryptedAccountsFileData {
            version = CredentialEnvelopeVersion,
            protection = CredentialProtection,
            userSid = CurrentUserSid().Value,
            createdAt = DateTime.UtcNow.ToString("o"),
            accounts = encrypted
        };
    }

    private static void ValidateEncryptedEnvelope(EncryptedAccountsFileData envelope)
    {
        if (envelope == null || envelope.version != CredentialEnvelopeVersion
            || !string.Equals(envelope.protection, CredentialProtection, StringComparison.Ordinal)
            || !string.Equals(envelope.userSid, CurrentUserSid().Value, StringComparison.Ordinal)
            || string.IsNullOrWhiteSpace(envelope.createdAt)
            || envelope.accounts == null || envelope.accounts.Count > 5000)
            throw new InvalidOperationException("DPAPI 凭据存储版本、用户绑定或结构无效；已拒绝明文回退");
        HashSet<string> ids = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
        foreach (EncryptedAccountEntry item in envelope.accounts)
        {
            if (item == null || string.IsNullOrWhiteSpace(item.id)
                || string.IsNullOrWhiteSpace(item.service) || !ids.Add(item.id)
                || string.IsNullOrWhiteSpace(item.usernameProtected)
                || string.IsNullOrWhiteSpace(item.secretProtected)
                || string.IsNullOrWhiteSpace(item.notesProtected))
                throw new InvalidOperationException("DPAPI 凭据记录结构或唯一 ID 无效");
        }
    }

    private static EncryptedAccountsFileData ReadEncryptedEnvelope(string path)
    {
        EnsurePrivateDirectoryAcl(Path.GetDirectoryName(path));
        EnsureNoReparsePath(path);
        if (!File.Exists(path))
            throw new InvalidOperationException("DPAPI 凭据存储不存在；请由用户显式运行 migrate --confirm。不会读取或回退到 accounts.json");
        EnsurePrivateFileAcl(path);
        if (new FileInfo(path).Length > 16 * 1024 * 1024)
            throw new InvalidOperationException("DPAPI 凭据存储超过安全读取上限");
        EncryptedAccountsFileData envelope;
        try { envelope = Json.Deserialize<EncryptedAccountsFileData>(ReadSafeText(path)); }
        catch (Exception error)
        {
            if (error is OutOfMemoryException) throw;
            throw new InvalidOperationException("DPAPI 凭据存储格式损坏；已拒绝明文回退");
        }
        ValidateEncryptedEnvelope(envelope);
        return envelope;
    }

    private static AccountEntry DecryptAccount(EncryptedAccountEntry item, bool includeNotes)
    {
        return new AccountEntry {
            id = item.id, service = item.service, url = item.url ?? "",
            software = item.software ?? "", secretType = item.secretType ?? "",
            username = UnprotectCredentialField(item.usernameProtected, item, "username"),
            secret = UnprotectCredentialField(item.secretProtected, item, "secret"),
            notes = includeNotes ? UnprotectCredentialField(item.notesProtected, item, "notes") : ""
        };
    }

    private static AccountsFileData DecryptAccounts(EncryptedAccountsFileData envelope)
    {
        ValidateEncryptedEnvelope(envelope);
        return new AccountsFileData {
            accounts = envelope.accounts.Select(item => DecryptAccount(item, true)).ToList()
        };
    }

    private static AccountsFileData LoadEncryptedAccounts(string path)
    {
        return DecryptAccounts(ReadEncryptedEnvelope(path));
    }

    private static bool AccountsEqual(AccountsFileData left, AccountsFileData right)
    {
        if (left == null || right == null || left.accounts == null || right.accounts == null
            || left.accounts.Count != right.accounts.Count) return false;
        for (int index = 0; index < left.accounts.Count; index++)
        {
            AccountEntry a = left.accounts[index], b = right.accounts[index];
            if (a == null || b == null
                || !string.Equals(a.id, b.id, StringComparison.Ordinal)
                || !string.Equals(a.service, b.service, StringComparison.Ordinal)
                || !string.Equals(a.url ?? "", b.url ?? "", StringComparison.Ordinal)
                || !string.Equals(a.software ?? "", b.software ?? "", StringComparison.Ordinal)
                || !string.Equals(a.username ?? "", b.username ?? "", StringComparison.Ordinal)
                || !string.Equals(a.secret ?? "", b.secret ?? "", StringComparison.Ordinal)
                || !string.Equals(a.secretType ?? "", b.secretType ?? "", StringComparison.Ordinal)
                || !string.Equals(a.notes ?? "", b.notes ?? "", StringComparison.Ordinal))
                return false;
        }
        return true;
    }

    private static void WriteEncryptedAccountsFile(string path, AccountsFileData plaintext)
    {
        EncryptedAccountsFileData envelope = EncryptAccounts(plaintext);
        string serialized = Json.Serialize(envelope);
        AtomicWriteText(path, serialized);
        EnsurePrivateFileAcl(path);
        AccountsFileData verified = LoadEncryptedAccounts(path);
        if (!AccountsEqual(plaintext, verified))
            throw new InvalidOperationException("DPAPI 加密结果回读校验失败；未退役明文源");
    }

    private static void SecureRetirePlaintextFile(string path)
    {
        EnsureNoReparsePath(path);
        if (!File.Exists(path)) return;
        EnsurePrivateFileAcl(path);
        FileInfo info = new FileInfo(path);
        if (info.Length > 16 * 1024 * 1024)
            throw new InvalidOperationException("明文源超过安全退役上限；请用户在本地单独处理");
        using (SafeFileHandle handle = OpenFileHandle(path, GenericWrite | FileReadAttributes, OpenExisting))
        using (FileStream stream = new FileStream(handle, FileAccess.Write))
        {
            byte[] zeros = new byte[64 * 1024];
            long remaining = stream.Length;
            stream.Position = 0;
            while (remaining > 0)
            {
                int count = (int)Math.Min(zeros.Length, remaining);
                stream.Write(zeros, 0, count);
                remaining -= count;
            }
            stream.Flush(true);
            Array.Clear(zeros, 0, zeros.Length);
        }
        File.Delete(path);
    }

    private static MigrationResult MigrateLegacyAccounts(bool replaceExisting, bool retirePlaintext)
    {
        string source = LegacyAccountsFile();
        string target = AccountsFile();
        Directory.CreateDirectory(Path.GetDirectoryName(source));
        EnsurePrivateDirectoryAcl(Path.GetDirectoryName(source));
        EnsureNoReparsePath(source);
        if (!File.Exists(source)) throw new InvalidOperationException("明文迁移源 accounts.json 不存在");
        EnsurePrivateFileAcl(source);
        if (string.Equals(Path.GetFullPath(source), Path.GetFullPath(target), StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("明文迁移源与 DPAPI 目标路径不能相同");
        bool targetExisted = File.Exists(target);
        string backupFile = null;
        string backupText = null;
        if (targetExisted)
        {
            EnsureNoReparsePath(target);
            EnsurePrivateFileAcl(target);
            if (!replaceExisting)
                throw new InvalidOperationException("DPAPI 存储已存在；不会覆盖。若确需更新，请使用 --replace（旧密文会先备份）");
            backupText = ReadSafeText(target);
            backupFile = Path.GetFileName(target) + ".backup-" + DateTime.UtcNow.ToString("yyyyMMddTHHmmssfffZ")
                + "-" + Guid.NewGuid().ToString("N").Substring(0, 8) + ".json";
            string backupPath = Path.Combine(Path.GetDirectoryName(target), backupFile);
            if (File.Exists(backupPath)) throw new InvalidOperationException("DPAPI 备份文件已存在，拒绝覆盖");
            AtomicWriteText(backupPath, backupText);
            EnsurePrivateFileAcl(backupPath);
        }

        AccountsFileData plaintext;
        try
        {
            if (new FileInfo(source).Length > 16 * 1024 * 1024)
                throw new InvalidOperationException("明文账号源超过安全读取上限");
            plaintext = Json.Deserialize<AccountsFileData>(ReadSafeText(source));
        }
        catch (Exception error)
        {
            if (error is OutOfMemoryException) throw;
            throw new InvalidOperationException("明文账号源格式损坏；原文件保持不变");
        }
        try
        {
            WriteEncryptedAccountsFile(target, plaintext);
        }
        catch
        {
            try
            {
                if (targetExisted && backupText != null) AtomicWriteText(target, backupText);
                else if (File.Exists(target)) File.Delete(target);
            }
            catch { }
            throw;
        }

        bool retired = false;
        if (retirePlaintext)
        {
            try
            {
                SecureRetirePlaintextFile(source);
                retired = !File.Exists(source);
            }
            catch
            {
                // The verified encrypted store remains usable. The caller is told
                // that the plaintext source remains and must handle it locally.
                retired = false;
            }
        }
        return new MigrationResult {
            accountCount = plaintext.accounts == null ? 0 : plaintext.accounts.Count,
            backupCreated = !string.IsNullOrEmpty(backupFile),
            backupFile = backupFile,
            plaintextRetired = retired
        };
    }

    private static PolicyEntry FindPolicy(string service, string url, string software)
    {
        string policyPath = PolicyFile();
        EnsurePrivateDirectoryAcl(Path.GetDirectoryName(policyPath));
        EnsureNoReparsePath(policyPath);
        if (!File.Exists(policyPath)) throw new InvalidOperationException("凭据使用策略不存在，请先由用户创建 credential-policy.json");
        EnsurePrivateFileAcl(policyPath);
        PolicyFileData data = Json.Deserialize<PolicyFileData>(ReadSafeText(policyPath));
        IEnumerable<PolicyEntry> matches = data.allow.Where(item => string.Equals(item.service, service, StringComparison.OrdinalIgnoreCase));
        if (!string.IsNullOrEmpty(url)) matches = matches.Where(item => !string.IsNullOrEmpty(item.url) && UrlMatches(item.url, url));
        if (!string.IsNullOrEmpty(software)) matches = matches.Where(item => string.Equals(item.software, software, StringComparison.OrdinalIgnoreCase));
        List<PolicyEntry> selected = matches.ToList();
        if (selected.Count == 0) throw new InvalidOperationException("该网站或软件未获凭据使用授权，请用户新增策略");
        if (selected.Count > 1) throw new InvalidOperationException("匹配到多个凭据策略，请进一步指定网址或软件");
        PolicyEntry policy = selected[0];
        if (policy.windowTitlePatterns == null || policy.windowTitlePatterns.Length == 0) throw new InvalidOperationException("该服务未配置窗口标题规则");
        return policy;
    }

    private static readonly Regex SecretTextPattern = new Regex(
        @"(?i)(?:\bsk-[a-z0-9_-]{8,}|\bsk_(?:live|test)_[a-z0-9]{16,}|\bgh[pousr]_[a-z0-9_]{20,}|\bgithub_pat_[a-z0-9_]{20,}|\bxox[baprs]-[a-z0-9-]{10,}|\bglpat-[a-z0-9_-]{20,}|\bnpm_[a-z0-9]{36}|\bpypi-[a-z0-9_-]{50,}|\bAIza[0-9a-z_-]{30,}|\bAKIA[0-9A-Z]{16}\b|\beyJ[a-z0-9_-]{10,}\.[a-z0-9_-]{10,}\.[a-z0-9_-]{10,}\b|-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----|(?:password|passwd|pwd|secret|token|refresh[ _-]?token|access[ _-]?token|auth[ _-]?token|cookie|authorization|credential|bearer|api[ _-]?key|private[ _-]?key|client[ _-]?secret|access[ _-]?key)[""']?\s*[:=]\s*[""']?[^\s,;""']+)",
        RegexOptions.Compiled | RegexOptions.IgnoreCase
    );

    private static string SafeErrorMessage(Exception error)
    {
        string message = error is InvalidOperationException
            ? error.Message
            : "凭据守卫执行失败，未返回异常细节";
        message = SecretTextPattern.Replace(message, "[已隐藏]");
        message = Regex.Replace(message, @"(?i)\b[A-Z]:\\[^\s""'<>]+", "[本地路径]");
        message = Regex.Replace(message, @"(?<!\w)/(?:home|users|root|tmp|var|opt|mnt|workspace)/[^\s""'<>]+", "[本地路径]");
        return message.Length > 512 ? message.Substring(0, 512) : message;
    }

    private static void ValidatePurpose(string purpose)
    {
        if (string.IsNullOrWhiteSpace(purpose) || purpose.Length > 160 || purpose.Any(char.IsControl))
            throw new InvalidOperationException("凭据用途必须是 1–160 个字符且不能包含控制字符");
        if (SecretTextPattern.IsMatch(purpose))
            throw new InvalidOperationException("凭据用途疑似包含密码、令牌或密钥，已拒绝写入审计日志");
    }

    private static Uri ParseHttpsAddress(string raw)
    {
        Uri uri;
        if (!Uri.TryCreate(raw, UriKind.Absolute, out uri)
            || !string.Equals(uri.Scheme, Uri.UriSchemeHttps, StringComparison.OrdinalIgnoreCase)
            || string.IsNullOrWhiteSpace(uri.IdnHost)
            || !string.IsNullOrEmpty(uri.UserInfo))
            throw new InvalidOperationException("网址必须是完整 HTTPS 地址，且不能包含 URL 用户信息");
        return uri;
    }

    private static string NormalizeUrl(string raw)
    {
        Uri uri = ParseHttpsAddress(raw);
        string port = uri.IsDefaultPort ? "" : ":" + uri.Port;
        string path = string.IsNullOrEmpty(uri.AbsolutePath) ? "/" : uri.AbsolutePath;
        return ("https://" + uri.IdnHost.ToLowerInvariant() + port + path).TrimEnd('/') + "/";
    }

    private static bool UrlMatches(string accountUrl, string requestedUrl)
    {
        string expected = NormalizeUrl(accountUrl);
        string requested = NormalizeUrl(requestedUrl);
        return requested.StartsWith(expected, StringComparison.OrdinalIgnoreCase);
    }

    private static string CreateRequest(string service, string accountId, string purpose, string targetTitle, string url, string software)
    {
        if (!string.IsNullOrEmpty(service)) ValidatePurpose(service);
        ValidatePurpose(purpose);
        if (!string.IsNullOrEmpty(accountId)) ValidatePurpose(accountId);
        if (!string.IsNullOrEmpty(targetTitle)) ValidatePurpose(targetTitle);
        if (!string.IsNullOrEmpty(software)) ValidatePurpose(software);
        AccountEntry account = FindAccount(service, accountId, url, software);
        service = account.service;
        ValidatePurpose(service);
        if (!string.IsNullOrEmpty(account.id)) ValidatePurpose(account.id);
        if (!string.IsNullOrEmpty(account.software)) ValidatePurpose(account.software);
        PolicyEntry policy = FindPolicy(service, url, software);
        bool accountHasUrl = !string.IsNullOrWhiteSpace(account.url);
        bool policyHasUrl = !string.IsNullOrWhiteSpace(policy.url);
        if (accountHasUrl != policy.requireHost || accountHasUrl != policyHasUrl)
            throw new InvalidOperationException("网站账号和凭据策略必须同时绑定 HTTPS 网址并启用 requireHost");
        if (accountHasUrl)
        {
            Uri accountUri = ParseHttpsAddress(account.url);
            ParseHttpsAddress(policy.url);
            if (!UrlMatches(policy.url, account.url)
                || policy.hostSuffixes == null
                || policy.hostSuffixes.Length == 0
                || !policy.hostSuffixes.Any(suffix => HostMatches(accountUri.IdnHost, suffix)))
                throw new InvalidOperationException("账号网址与凭据策略的 HTTPS 域名范围不一致");
        }
        if (string.IsNullOrEmpty(targetTitle)) targetTitle = policy.windowTitlePatterns[0];
        ValidatePurpose(targetTitle);
        if (!policy.windowTitlePatterns.Any(pattern => Regex.IsMatch(targetTitle, pattern, RegexOptions.IgnoreCase)))
            throw new InvalidOperationException("目标窗口标题不在允许范围内");
        EnsureNoReparsePath(StateRoot());
        Directory.CreateDirectory(StateRoot());
        string id = Guid.NewGuid().ToString("N");
        RequestPlan plan = new RequestPlan
        {
            requestId = id,
            service = service,
            accountId = string.IsNullOrEmpty(account.id) ? service : account.id,
            purpose = purpose,
            targetTitle = targetTitle,
            url = accountHasUrl ? NormalizeUrl(account.url) : "",
            software = account.software ?? "",
            expiresUtc = DateTime.UtcNow.AddSeconds(RequestLifetimeSeconds).ToString("o"),
            used = false
        };
        plan.signature = Sign(PlanText(plan));
        string requestsDirectory = Path.Combine(StateRoot(), "requests");
        EnsureNoReparsePath(requestsDirectory);
        Directory.CreateDirectory(requestsDirectory);
        EnsureNoReparsePath(requestsDirectory);
        string path = Path.Combine(requestsDirectory, id + ".json");
        AtomicWriteText(path, Json.Serialize(plan));
        Audit(service, purpose, "request-created");
        return id;
    }

    private static void FillRequest(string requestId)
    {
        FillRequestAtWindow(requestId, GetForegroundWindow(), null);
    }

    private static void FillRequestAtWindow(string requestId, IntPtr targetWindow, AutomationElement focusedElement)
    {
        Guid parsedRequestId;
        if (!Guid.TryParseExact(requestId, "N", out parsedRequestId)) throw new InvalidOperationException("一次性请求编号无效");
        using (Mutex mutex = new Mutex(false, "ArborRelayCredentialBroker"))
        {
            if (!mutex.WaitOne(5000)) throw new InvalidOperationException("凭据守卫正忙，请稍后重试");
            try
            {
                string path = Path.Combine(StateRoot(), "requests", requestId + ".json");
                EnsureNoReparsePath(path);
                if (!File.Exists(path)) throw new InvalidOperationException("一次性请求不存在");
                RequestPlan plan = Json.Deserialize<RequestPlan>(ReadSafeText(path));
                if (plan.used) throw new InvalidOperationException("一次性请求已使用");
                if (!string.Equals(plan.signature, Sign(PlanText(plan)), StringComparison.Ordinal)) throw new InvalidOperationException("一次性请求签名校验失败");
                if (DateTime.Parse(plan.expiresUtc, null, System.Globalization.DateTimeStyles.RoundtripKind) < DateTime.UtcNow) throw new InvalidOperationException("一次性请求已过期");
                AccountEntry account = FindAccount(plan.service, plan.accountId, plan.url, plan.software);
                PolicyEntry policy = FindPolicy(plan.service, plan.url, plan.software);
                string title = WindowTitle(targetWindow);
                if (!policy.windowTitlePatterns.Any(pattern => Regex.IsMatch(title, pattern, RegexOptions.IgnoreCase))) throw new InvalidOperationException("当前前台窗口不是允许的登录目标");
                ValidateCurrentHost(policy, plan.url, targetWindow, plan.targetTitle);
                SetForegroundFocusWarning(plan.targetTitle, targetWindow);
                // Consume the one-time request before touching the UI. A crash after typing
                // must never leave a replayable credential-fill request.
                plan.used = true;
                AtomicWriteText(path, Json.Serialize(plan));
                Audit(plan.service, plan.purpose, "request-consumed");
                SetLoginValues(account, targetWindow, focusedElement, plan.targetTitle, policy, plan.url);
                Audit(plan.service, plan.purpose, "credentials-filled-without-submit");
            }
            finally { mutex.ReleaseMutex(); }
        }
    }

    private static void SetLoginValues(
        AccountEntry account,
        IntPtr targetWindow,
        AutomationElement focusedElement,
        string expectedTitle,
        PolicyEntry policy,
        string expectedUrl
    )
    {
        SetForegroundFocusWarning(expectedTitle, targetWindow);
        ValidateCurrentHost(policy, expectedUrl, targetWindow, expectedTitle);
        AutomationElement current = focusedElement ?? AutomationElement.FocusedElement;
        AutomationElement root = AutomationElement.FromHandle(targetWindow);
        AutomationElementCollection edits = root.FindAll(
            TreeScope.Descendants,
            new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit)
        );
        string currentId = RuntimeId(current);
        int index = -1;
        for (int item = 0; item < edits.Count; item++)
            if (RuntimeId(edits[item]) == currentId) { index = item; break; }
        if (index < 0 || index + 1 >= edits.Count)
            throw new InvalidOperationException("找不到当前用户名输入框及其密码框，未输入秘密");
        if (edits[index].Current.IsPassword || !edits[index + 1].Current.IsPassword)
            throw new InvalidOperationException("无法确认焦点输入框为用户名且下一个输入框为密码，已拒绝输入");

        ValuePattern usernamePattern = null;
        ValuePattern passwordPattern = null;
        try
        {
            usernamePattern = (ValuePattern)edits[index].GetCurrentPattern(ValuePattern.Pattern);
            passwordPattern = (ValuePattern)edits[index + 1].GetCurrentPattern(ValuePattern.Pattern);
        }
        catch { }
        if (usernamePattern != null && passwordPattern != null)
        {
            SetForegroundFocusWarning(expectedTitle, targetWindow);
            ValidateCurrentHost(policy, expectedUrl, targetWindow, expectedTitle);
            if (RuntimeId(AutomationElement.FocusedElement) != RuntimeId(edits[index]))
                throw new InvalidOperationException("用户名输入框焦点已变化，已拒绝输入");
            usernamePattern.SetValue(account.username);
            edits[index + 1].SetFocus();
            Application.DoEvents();
            SetForegroundFocusWarning(expectedTitle, targetWindow);
            ValidateCurrentHost(policy, expectedUrl, targetWindow, expectedTitle);
            AutomationElement passwordFocused = AutomationElement.FocusedElement;
            if (passwordFocused == null || RuntimeId(passwordFocused) != RuntimeId(edits[index + 1])
                || !passwordFocused.Current.IsPassword)
                throw new InvalidOperationException("密码输入框焦点已变化，已拒绝输入秘密");
            passwordPattern.SetValue(account.secret);
            return;
        }

        SendText(account.username, targetWindow, expectedTitle, edits[index], false, policy, expectedUrl);
        FocusNextInput(targetWindow, current, expectedTitle, edits[index + 1], policy, expectedUrl);
        AutomationElement nowFocused = AutomationElement.FocusedElement;
        if (RuntimeId(nowFocused) != RuntimeId(edits[index + 1]) || !nowFocused.Current.IsPassword)
            throw new InvalidOperationException("密码输入框未保持焦点，已拒绝输入秘密");
        SendText(account.secret, targetWindow, expectedTitle, edits[index + 1], true, policy, expectedUrl);
    }

    private static void FocusNextInput(
        IntPtr targetWindow,
        AutomationElement current,
        string expectedTitle,
        AutomationElement expectedPassword,
        PolicyEntry policy,
        string expectedUrl
    )
    {
        SetForegroundFocusWarning(expectedTitle, targetWindow);
        ValidateCurrentHost(policy, expectedUrl, targetWindow, expectedTitle);
        AutomationElement root = AutomationElement.FromHandle(targetWindow);
        AutomationElementCollection edits = root.FindAll(
            TreeScope.Descendants,
            new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit)
        );
        string currentId = RuntimeId(current);
        int index = -1;
        for (int item = 0; item < edits.Count; item++)
            if (RuntimeId(edits[item]) == currentId) { index = item; break; }
        if (index < 0 || index + 1 >= edits.Count
            || RuntimeId(edits[index + 1]) != RuntimeId(expectedPassword)
            || !edits[index + 1].Current.IsPassword)
            throw new InvalidOperationException("密码输入框位置发生变化，已拒绝输入秘密");
        edits[index + 1].SetFocus();
        Application.DoEvents();
        Thread.Sleep(100);
        SetForegroundFocusWarning(expectedTitle, targetWindow);
        ValidateCurrentHost(policy, expectedUrl, targetWindow, expectedTitle);
        AutomationElement focused = AutomationElement.FocusedElement;
        if (RuntimeId(focused) != RuntimeId(edits[index + 1]) || !focused.Current.IsPassword)
            throw new InvalidOperationException("焦点未切换到预期密码输入框，未输入秘密");
    }

    private static string RuntimeId(AutomationElement element)
    {
        return string.Join(",", element.GetRuntimeId());
    }

    private static void SetForegroundFocusWarning(string expectedTitle, IntPtr targetWindow)
    {
        if (string.IsNullOrEmpty(expectedTitle)) throw new InvalidOperationException("目标标题为空");
        if (targetWindow == IntPtr.Zero || GetForegroundWindow() != targetWindow)
            throw new InvalidOperationException("前台窗口已变化，未输入秘密");
        string actualTitle = WindowTitle(targetWindow);
        if (!string.Equals(actualTitle, expectedTitle, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("当前前台窗口标题与一次性授权目标不完全一致，未输入秘密");
    }

    private static void AtomicWriteText(string path, string content)
    {
        EnsureNoReparsePath(path);
        string directory = Path.GetDirectoryName(path);
        Directory.CreateDirectory(directory);
        EnsurePrivateDirectoryAcl(directory);
        EnsureNoReparsePath(path);
        string temporary = path + "." + Guid.NewGuid().ToString("N") + ".tmp";
        EnsureNoReparsePath(temporary);
        try
        {
            byte[] bytes = new UTF8Encoding(false).GetBytes(content);
            using (FileStream stream = new FileStream(temporary, FileMode.CreateNew, FileAccess.Write, FileShare.None))
            {
                stream.Write(bytes, 0, bytes.Length);
                stream.Flush(true);
            }
            EnsureNoReparsePath(temporary);
            if (File.Exists(path))
            {
                EnsureNoReparsePath(path);
                File.Replace(temporary, path, null);
            }
            else
            {
                File.Move(temporary, path);
            }
            EnsureNoReparsePath(path);
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
        }
    }

    private static string PlanText(RequestPlan plan)
    {
        return string.Join("\n", plan.requestId, plan.service, plan.accountId, plan.purpose, plan.targetTitle, plan.url, plan.software, plan.expiresUtc);
    }

    private static string Sign(string text)
    {
        EnsurePrivateDirectoryAcl(StateRoot());
        EnsureNoReparsePath(StateRoot());
        string path = Path.Combine(StateRoot(), "broker.key");
        EnsureNoReparsePath(path);
        if (!File.Exists(path))
        {
            byte[] key = new byte[64];
            using (RNGCryptoServiceProvider random = new RNGCryptoServiceProvider()) random.GetBytes(key);
            Directory.CreateDirectory(StateRoot());
            EnsureNoReparsePath(path);
            try
            {
                using (FileStream stream = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None))
                {
                    stream.Write(key, 0, key.Length);
                    stream.Flush(true);
                }
            }
            catch (IOException)
            {
                if (!File.Exists(path)) throw;
            }
            EnsureNoReparsePath(path);
            File.SetAttributes(path, File.GetAttributes(path) | FileAttributes.Hidden);
        }
        EnsurePrivateFileAcl(path);
        using (HMACSHA256 hmac = new HMACSHA256(ReadSafeBytes(path)))
            return Convert.ToBase64String(hmac.ComputeHash(Encoding.UTF8.GetBytes(text)));
    }

    private static string ForegroundTitle()
    {
        return WindowTitle(GetForegroundWindow());
    }

    private static string WindowTitle(IntPtr handle)
    {
        if (handle == IntPtr.Zero) throw new InvalidOperationException("没有前台窗口");
        StringBuilder title = new StringBuilder(1024);
        GetWindowText(handle, title, title.Capacity);
        return title.ToString();
    }

    private static bool IsSupportedBrowserWindow(IntPtr targetWindow)
    {
        if (targetWindow == IntPtr.Zero) return false;
        uint processId;
        GetWindowThreadProcessId(targetWindow, out processId);
        if (processId == 0) return false;
        try
        {
            using (Process process = Process.GetProcessById((int)processId))
            {
                string name = process.ProcessName;
                string[] supported = { "chrome", "chromium", "msedge", "firefox", "brave", "vivaldi", "opera", "arc" };
                return supported.Any(item => string.Equals(name, item, StringComparison.OrdinalIgnoreCase));
            }
        }
        catch { return false; }
    }

    private static bool IsBrowserAddressControl(AutomationElement element)
    {
        try
        {
            string automationId = element.Current.AutomationId ?? "";
            string name = element.Current.Name ?? "";
            string[] markers = {
                "address and search bar", "omnibox", "urlbar-input",
                "addressbar", "address bar", "location bar"
            };
            return markers.Any(marker =>
                automationId.IndexOf(marker, StringComparison.OrdinalIgnoreCase) >= 0
                || name.IndexOf(marker, StringComparison.OrdinalIgnoreCase) >= 0);
        }
        catch { return false; }
    }

    private static string BrowserAddress(IntPtr targetWindow)
    {
        if (targetWindow == IntPtr.Zero || GetForegroundWindow() != targetWindow
            || !IsSupportedBrowserWindow(targetWindow)) return null;
        try
        {
            AutomationElement root = AutomationElement.FromHandle(targetWindow);
            AutomationElementCollection edits = root.FindAll(
                TreeScope.Descendants,
                new PropertyCondition(AutomationElement.ControlTypeProperty, ControlType.Edit)
            );
            List<string> candidates = new List<string>();
            foreach (AutomationElement edit in edits)
            {
                if (!IsBrowserAddressControl(edit)) continue;
                try
                {
                    ValuePattern value = (ValuePattern)edit.GetCurrentPattern(ValuePattern.Pattern);
                    string text = value.Current.Value;
                    if (string.IsNullOrWhiteSpace(text)) continue;
                    ParseHttpsAddress(text);
                    candidates.Add(text);
                }
                catch { }
            }
            return candidates.Count == 1 ? candidates[0] : null;
        }
        catch { return null; }
    }

    private static string HostFromAddress(string address)
    {
        return ParseHttpsAddress(address).IdnHost;
    }

    private static bool HostMatches(string host, string suffix)
    {
        suffix = suffix.Trim().TrimStart('.').ToLowerInvariant();
        host = host.Trim().TrimEnd('.').ToLowerInvariant();
        return host == suffix || host.EndsWith("." + suffix, StringComparison.OrdinalIgnoreCase);
    }

    private static void ValidateAddressAgainstExpected(PolicyEntry policy, string expectedUrl, string currentUrl)
    {
        Uri expected = ParseHttpsAddress(expectedUrl);
        Uri current = ParseHttpsAddress(currentUrl);
        if (policy.hostSuffixes == null || policy.hostSuffixes.Length == 0
            || !policy.hostSuffixes.Any(suffix => HostMatches(expected.IdnHost, suffix)))
            throw new InvalidOperationException("账号网址不在凭据策略允许域名范围内");
        // The suffix allowlist constrains which account hosts may be configured; it
        // must not permit a different sibling subdomain to receive this account's secret.
        if (!string.Equals(current.IdnHost, expected.IdnHost, StringComparison.OrdinalIgnoreCase)
            || current.Port != expected.Port)
            throw new InvalidOperationException("当前 HTTPS 主机或端口与本次凭据绑定目标不一致，已拒绝输入秘密");
    }

    private static void ValidateCurrentHost(PolicyEntry policy, string expectedUrl, IntPtr targetWindow, string expectedTitle)
    {
        bool hasExpectedUrl = !string.IsNullOrWhiteSpace(expectedUrl);
        if (!hasExpectedUrl)
        {
            if (policy.requireHost)
                throw new InvalidOperationException("网站凭据策略要求验证域名，但一次性请求没有绑定网址");
            return;
        }
        if (!policy.requireHost)
            throw new InvalidOperationException("网站账号必须启用 requireHost，已拒绝输入凭据");
        if (policy.hostSuffixes == null || policy.hostSuffixes.Length == 0)
            throw new InvalidOperationException("网站凭据策略没有允许域名，已拒绝输入凭据");

        Uri expected = ParseHttpsAddress(expectedUrl);
        if (!policy.hostSuffixes.Any(suffix => HostMatches(expected.IdnHost, suffix)))
            throw new InvalidOperationException("账号网址不在凭据策略允许域名范围内");
        SetForegroundFocusWarning(expectedTitle, targetWindow);
        string address = BrowserAddress(targetWindow);
        if (string.IsNullOrWhiteSpace(address))
            throw new InvalidOperationException("无法验证受支持浏览器的地址栏，未输入秘密");
        ValidateAddressAgainstExpected(policy, expectedUrl, address);
    }

    private const uint InputKeyboard = 1;
    private const uint KeyeventfUnicode = 0x0004;
    private const uint KeyeventfKeyup = 0x0002;

    private static void SendText(
        string value,
        IntPtr targetWindow,
        string expectedTitle,
        AutomationElement expectedInput,
        bool expectPassword,
        PolicyEntry policy,
        string expectedUrl
    )
    {
        string expectedInputId = RuntimeId(expectedInput);
        foreach (char character in value)
        {
            SetForegroundFocusWarning(expectedTitle, targetWindow);
            ValidateCurrentHost(policy, expectedUrl, targetWindow, expectedTitle);
            AutomationElement focused = AutomationElement.FocusedElement;
            if (focused == null || RuntimeId(focused) != expectedInputId
                || focused.Current.IsPassword != expectPassword)
                throw new InvalidOperationException("输入焦点或字段类型发生变化，已停止发送秘密");
            SendUnicode(character);
        }
    }

    private static void SendTab()
    {
        keybd_event(0x09, 0x0f, 0, UIntPtr.Zero);
        Thread.Sleep(20);
        keybd_event(0x09, 0x0f, KeyeventfKeyup, UIntPtr.Zero);
    }

    private static void SendUnicode(char character)
    {
        INPUT[] inputs = new INPUT[2];
        inputs[0].type = InputKeyboard;
        inputs[0].U.ki.wScan = character;
        inputs[0].U.ki.dwFlags = KeyeventfUnicode;
        inputs[1].type = InputKeyboard;
        inputs[1].U.ki.wScan = character;
        inputs[1].U.ki.dwFlags = KeyeventfUnicode | KeyeventfKeyup;
        SendNativeInputs(inputs);
    }

    private static void SendNativeInputs(INPUT[] inputs)
    {
        uint sent = SendInput((uint)inputs.Length, inputs, Marshal.SizeOf(typeof(INPUT)));
        if (sent != inputs.Length) throw new InvalidOperationException("Windows 未能接收全部键盘输入");
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct INPUT { public uint type; public InputUnion U; }
    [StructLayout(LayoutKind.Explicit)]
    private struct InputUnion
    {
        [FieldOffset(0)] public MouseInput mi;
        [FieldOffset(0)] public KeyboardInput ki;
        [FieldOffset(0)] public HardwareInput hi;
    }
    [StructLayout(LayoutKind.Sequential)]
    private struct MouseInput { public int dx; public int dy; public uint mouseData; public uint dwFlags; public uint time; public UIntPtr dwExtraInfo; }
    [StructLayout(LayoutKind.Sequential)]
    private struct KeyboardInput { public ushort wVk; public ushort wScan; public uint dwFlags; public uint time; public UIntPtr dwExtraInfo; }
    [StructLayout(LayoutKind.Sequential)]
    private struct HardwareInput { public uint uMsg; public ushort wParamL; public ushort wParamH; }

    private static void Audit(string service, string purpose, string result)
    {
        ValidatePurpose(service);
        ValidatePurpose(purpose);
        EnsurePrivateDirectoryAcl(StateRoot());
        EnsureNoReparsePath(StateRoot());
        string path = Path.Combine(StateRoot(), "audit.jsonl");
        EnsureNoReparsePath(path);
        byte[] bytes = new UTF8Encoding(false).GetBytes(
            Json.Serialize(new { utc = DateTime.UtcNow.ToString("o"), service, purpose, result }) + "\n"
        );
        if (!File.Exists(path))
        {
            try
            {
                using (FileStream create = new FileStream(path, FileMode.CreateNew, FileAccess.Write, FileShare.None)) { create.Flush(true); }
            }
            catch (IOException)
            {
                if (!File.Exists(path)) throw;
            }
        }
        EnsurePrivateFileAcl(path);
        SafeFileHandle auditHandle = OpenFileHandle(path, GenericWrite | FileReadAttributes, OpenExisting);
        using (FileStream stream = new FileStream(auditHandle, FileAccess.Write))
        {
            stream.Seek(0, SeekOrigin.End);
            stream.Write(bytes, 0, bytes.Length);
            stream.Flush(true);
        }
        EnsureNoReparsePath(path);
        File.SetAttributes(path, File.GetAttributes(path) | FileAttributes.Hidden);
    }

    private static void WriteResult(object value)
    {
        Console.OutputEncoding = Encoding.UTF8;
        Console.WriteLine(Json.Serialize(value));
    }

    private static bool ExpectInvalidOperation(Action action)
    {
        try { action(); }
        catch (InvalidOperationException) { return true; }
        return false;
    }

    private static int SelfTest()
    {
        SelfTestMode = true;
        string productionRoot = WorkspaceRoot();
        string sandboxRoot = Environment.GetEnvironmentVariable("ARBORRELAY_BROKER_TEST_SANDBOX");
        if (string.IsNullOrWhiteSpace(sandboxRoot))
            throw new InvalidOperationException("自测必须指定独立的 ARBORRELAY_BROKER_TEST_SANDBOX");
        sandboxRoot = Path.GetFullPath(sandboxRoot);
        if (!Directory.Exists(sandboxRoot))
            throw new InvalidOperationException("自测沙箱目录必须由测试运行器预先创建");
        if (IsPathWithin(productionRoot, sandboxRoot) || IsPathWithin(sandboxRoot, productionRoot))
            throw new InvalidOperationException("自测沙箱不能位于 ArborRelay 根目录内，也不能包含 ArborRelay 根目录");
        if (string.IsNullOrEmpty(Environment.GetEnvironmentVariable("ARBORRELAY_ACCOUNTS"))
            || string.IsNullOrEmpty(Environment.GetEnvironmentVariable("ARBORRELAY_LEGACY_ACCOUNTS"))
            || string.IsNullOrEmpty(Environment.GetEnvironmentVariable("ARBORRELAY_CREDENTIAL_POLICY"))
            || string.IsNullOrEmpty(Environment.GetEnvironmentVariable("ARBORRELAY_BROKER_STATE")))
            throw new InvalidOperationException("自测必须显式指定独立的加密账号、明文迁移源、策略和状态沙箱");

        string testAccounts = Path.GetFullPath(Environment.GetEnvironmentVariable("ARBORRELAY_ACCOUNTS"));
        string testLegacyAccounts = Path.GetFullPath(Environment.GetEnvironmentVariable("ARBORRELAY_LEGACY_ACCOUNTS"));
        string testPolicy = Path.GetFullPath(Environment.GetEnvironmentVariable("ARBORRELAY_CREDENTIAL_POLICY"));
        string testState = Path.GetFullPath(Environment.GetEnvironmentVariable("ARBORRELAY_BROKER_STATE"));
        string[] isolatedPaths = { testAccounts, testLegacyAccounts, testPolicy, testState };
        if (isolatedPaths.Any(path => !IsPathWithin(sandboxRoot, path))
            || isolatedPaths.Distinct(StringComparer.OrdinalIgnoreCase).Count() != isolatedPaths.Length
            || isolatedPaths.Any(left => isolatedPaths.Any(right => !string.Equals(left, right, StringComparison.OrdinalIgnoreCase)
                && (IsPathWithin(left, right) || IsPathWithin(right, left)))))
            throw new InvalidOperationException("自测加密账号、明文迁移源、策略和状态路径必须互相隔离且全部位于独立沙箱内");
        EnsureNoReparsePath(sandboxRoot, sandboxRoot);
        string hardLinkAlias = Path.Combine(sandboxRoot, "accounts-hardlink.json");
        try
        {
            if ((File.GetAttributes(hardLinkAlias) & FileAttributes.ReparsePoint) != 0)
                throw new InvalidOperationException("自测沙箱中的硬链接样本路径不能是重解析点");
            File.Delete(hardLinkAlias);
        }
        catch (FileNotFoundException) { }
        catch (DirectoryNotFoundException) { }
        EnsureNoReparsePath(testAccounts, sandboxRoot);
        EnsureNoReparsePath(testLegacyAccounts, sandboxRoot);
        EnsureNoReparsePath(testPolicy, sandboxRoot);
        EnsureNoReparsePath(testState, sandboxRoot);

        string pinnedAccounts = ProductionAccountsFile();
        string pinnedLegacyAccounts = ProductionLegacyAccountsFile();
        string pinnedPolicy = ProductionPolicyFile();
        string pinnedState = ProductionStateRoot();
        SelfTestMode = false;
        string runtimeAccounts = AccountsFile();
        string runtimeLegacyAccounts = LegacyAccountsFile();
        string runtimePolicy = PolicyFile();
        string runtimeState = StateRoot();
        SelfTestMode = true;
        if (!string.Equals(runtimeAccounts, pinnedAccounts, StringComparison.OrdinalIgnoreCase)
            || !string.Equals(runtimeLegacyAccounts, pinnedLegacyAccounts, StringComparison.OrdinalIgnoreCase)
            || !string.Equals(runtimePolicy, pinnedPolicy, StringComparison.OrdinalIgnoreCase)
            || !string.Equals(runtimeState, pinnedState, StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("生产凭据路径不应接受测试环境变量重定向");
        if (IsPathWithin(sandboxRoot, pinnedAccounts) || IsPathWithin(sandboxRoot, pinnedLegacyAccounts)
            || IsPathWithin(sandboxRoot, pinnedPolicy) || IsPathWithin(sandboxRoot, pinnedState))
            throw new InvalidOperationException("生产凭据路径被测试环境变量重定向");

        if (HostFromAddress("https://portal.example/") != "portal.example")
            throw new InvalidOperationException("HTTPS 地址解析自测失败");
        bool httpBlocked = false;
        try { HostFromAddress("http://portal.example/"); } catch (InvalidOperationException) { httpBlocked = true; }
        if (!httpBlocked) throw new InvalidOperationException("HTTP 登录页未被拒绝");
        bool userInfoBlocked = false;
        try { NormalizeUrl("https://user:pass@portal.example/"); } catch (InvalidOperationException) { userInfoBlocked = true; }
        if (!userInfoBlocked) throw new InvalidOperationException("包含 URL 用户信息的地址未被拒绝");
        bool hostPolicyMismatchBlocked = false;
        try { ValidateCurrentHost(new PolicyEntry { requireHost = false }, "https://portal.example/", IntPtr.Zero, "Broker Test Window"); }
        catch (InvalidOperationException) { hostPolicyMismatchBlocked = true; }
        if (!hostPolicyMismatchBlocked) throw new InvalidOperationException("网站账号未启用 requireHost 时未被拒绝");
        if (!HostMatches("login.portal.example", "portal.example")
            || HostMatches("portal.example.attacker.invalid", "portal.example"))
            throw new InvalidOperationException("域名后缀边界校验失败");
        bool siblingHostBlocked = false;
        try
        {
            ValidateAddressAgainstExpected(
                new PolicyEntry { hostSuffixes = new[] { "portal.example" } },
                "https://login.portal.example/",
                "https://other.portal.example/"
            );
        }
        catch (InvalidOperationException) { siblingHostBlocked = true; }
        if (!siblingHostBlocked)
            throw new InvalidOperationException("同一允许域名后缀下的其他子域名未被拒绝");
        bool mismatchedPortBlocked = false;
        try
        {
            ValidateAddressAgainstExpected(
                new PolicyEntry { hostSuffixes = new[] { "portal.example" } },
                "https://login.portal.example/",
                "https://login.portal.example:8443/"
            );
        }
        catch (InvalidOperationException) { mismatchedPortBlocked = true; }
        if (!mismatchedPortBlocked)
            throw new InvalidOperationException("与账号绑定网址不同的端口未被拒绝");

        bool purposeSecretBlocked = false;
        try { ValidatePurpose("password=must-not-be-a-purpose"); } catch (InvalidOperationException) { purposeSecretBlocked = true; }
        if (!purposeSecretBlocked) throw new InvalidOperationException("含秘密值的审计用途未被拒绝");
        string safeError = SafeErrorMessage(new InvalidOperationException(@"C:\Users\Alice\private.txt password=secret-value"));
        if (safeError.Contains("Alice") || safeError.Contains("secret-value"))
            throw new InvalidOperationException("错误响应未清理本地路径或秘密值");
        if (SafeErrorMessage(new IOException(@"C:\Users\Alice\private.txt")) != "凭据守卫执行失败，未返回异常细节")
            throw new InvalidOperationException("未知异常细节未被隐藏");
        bool jsonPurposeSecretBlocked = false;
        try { ValidatePurpose("{\"apiKey\":\"must-not-be-a-purpose\"}"); } catch (InvalidOperationException) { jsonPurposeSecretBlocked = true; }
        if (!jsonPurposeSecretBlocked) throw new InvalidOperationException("JSON 格式秘密值未从审计用途中拦截");
        string[] rawSecretSamples = {
            "ghp_" + new string('a', 36), "xoxb-" + new string('a', 30),
            "AKIA" + new string('A', 16), "AIza" + new string('a', 30),
            "sk_live_" + new string('a', 24), "github_pat_" + new string('a', 30),
            "glpat-" + new string('a', 24), "npm_" + new string('a', 36),
            "pypi-" + new string('a', 55),
            "eyJ" + new string('a', 16) + "." + new string('b', 16) + "." + new string('c', 16)
        };
        foreach (string rawSecret in rawSecretSamples)
        {
            bool rawSecretBlocked = false;
            try { ValidatePurpose(rawSecret); } catch (InvalidOperationException) { rawSecretBlocked = true; }
            if (!rawSecretBlocked) throw new InvalidOperationException("常见原始令牌格式未从审计用途中拦截");
        }

        const string service = "test-service";
        const string fakeSecret = "Fake{}+^%~()[]Password123";
        Directory.CreateDirectory(Path.GetDirectoryName(AccountsFile()));
        Directory.CreateDirectory(Path.GetDirectoryName(PolicyFile()));
        EnsureNoReparsePath(AccountsFile(), sandboxRoot);
        EnsureNoReparsePath(PolicyFile(), sandboxRoot);
        if (File.Exists(AccountsFile())) File.SetAttributes(AccountsFile(), FileAttributes.Normal);
        if (File.Exists(LegacyAccountsFile())) File.SetAttributes(LegacyAccountsFile(), FileAttributes.Normal);
        if (File.Exists(PolicyFile())) File.SetAttributes(PolicyFile(), FileAttributes.Normal);
        AccountsFileData fakeAccounts = new AccountsFileData {
            accounts = new List<AccountEntry> {
                new AccountEntry {
                    id = "fake", service = service, url = "", software = "Broker Test Software",
                    username = "broker-user", secretType = "test-only", secret = fakeSecret,
                    notes = ""
                }
            }
        };
        WriteEncryptedAccountsFile(AccountsFile(), fakeAccounts);
        File.WriteAllText(LegacyAccountsFile(), Json.Serialize(fakeAccounts), new UTF8Encoding(false));
        EnsurePrivateFileAcl(LegacyAccountsFile());
        File.WriteAllText(PolicyFile(), Json.Serialize(new PolicyFileData {
            allow = new List<PolicyEntry> {
                new PolicyEntry {
                    service = service, url = "", software = "Broker Test Software",
                    requireHost = false, windowTitlePatterns = new[] { "^Broker Test Window$" },
                    hostSuffixes = new string[0]
                }
            }
        }), new UTF8Encoding(false));

        EnsureNoReparsePath(AccountsFile(), sandboxRoot);
        EnsureNoReparsePath(PolicyFile(), sandboxRoot);
        DirectoryInfo accountsDirectory = new DirectoryInfo(Path.GetDirectoryName(AccountsFile()));
        DirectorySecurity unsafeDirectoryAcl = accountsDirectory.GetAccessControl(AccessControlSections.Access);
        unsafeDirectoryAcl.AddAccessRule(new FileSystemAccessRule(
            new SecurityIdentifier(WellKnownSidType.WorldSid, null), FileSystemRights.ReadAndExecute,
            InheritanceFlags.ContainerInherit | InheritanceFlags.ObjectInherit, PropagationFlags.None, AccessControlType.Allow));
        accountsDirectory.SetAccessControl(unsafeDirectoryAcl);
        FileInfo accountsFile = new FileInfo(AccountsFile());
        FileSecurity unsafeFileAcl = accountsFile.GetAccessControl(AccessControlSections.Access);
        unsafeFileAcl.AddAccessRule(new FileSystemAccessRule(
            new SecurityIdentifier(WellKnownSidType.WorldSid, null), FileSystemRights.FullControl, AccessControlType.Allow));
        accountsFile.SetAccessControl(unsafeFileAcl);
        EnsurePrivateDirectoryAcl(Path.GetDirectoryName(AccountsFile()));
        EnsurePrivateFileAcl(AccountsFile());
        FileInfo policyFile = new FileInfo(PolicyFile());
        FileSecurity unsafePolicyAcl = policyFile.GetAccessControl(AccessControlSections.Access);
        unsafePolicyAcl.AddAccessRule(new FileSystemAccessRule(
            new SecurityIdentifier(WellKnownSidType.WorldSid, null), FileSystemRights.FullControl, AccessControlType.Allow));
        policyFile.SetAccessControl(unsafePolicyAcl);
        EnsurePrivateFileAcl(PolicyFile());

        string originalAccounts = ReadSafeText(AccountsFile());
        string originalPolicy = ReadSafeText(PolicyFile());
        string originalLegacyAccounts = ReadSafeText(LegacyAccountsFile());
        AccountsFileData dpapiRoundTrip = LoadEncryptedAccounts(AccountsFile());
        bool dpapiUnavailableProtectBlocked = false;
        bool dpapiUnavailableUnprotectBlocked = false;
        bool dpapiUnavailableNoFallback = false;
        try
        {
            SimulateDpapiUnavailableForSelfTest = true;
            dpapiUnavailableProtectBlocked = ExpectInvalidOperation(() => EncryptAccounts(fakeAccounts) );
            dpapiUnavailableUnprotectBlocked = ExpectInvalidOperation(() => LoadEncryptedAccounts(AccountsFile()));
            dpapiUnavailableNoFallback = ExpectInvalidOperation(
                () => FindAccount(service, "fake", "", "Broker Test Software")
            );
        }
        finally { SimulateDpapiUnavailableForSelfTest = false; }
        if (!dpapiUnavailableProtectBlocked || !dpapiUnavailableUnprotectBlocked || !dpapiUnavailableNoFallback)
            throw new InvalidOperationException("DPAPI 不可用时未 fail closed 或发生明文回退");
        if (dpapiRoundTrip.accounts.Count != 1
            || dpapiRoundTrip.accounts[0].username != "broker-user"
            || dpapiRoundTrip.accounts[0].secret != fakeSecret
            || ReadSafeText(AccountsFile()).Contains(fakeSecret))
            throw new InvalidOperationException("DPAPI CurrentUser 往返测试失败或密文文件包含明文");

        bool wrongVersionBlocked = false;
        EncryptedAccountsFileData tamperedEnvelope = Json.Deserialize<EncryptedAccountsFileData>(originalAccounts);
        tamperedEnvelope.version = CredentialEnvelopeVersion + 1;
        AtomicWriteText(AccountsFile(), Json.Serialize(tamperedEnvelope));
        wrongVersionBlocked = ExpectInvalidOperation(() => LoadEncryptedAccounts(AccountsFile()));
        AtomicWriteText(AccountsFile(), originalAccounts);
        if (!wrongVersionBlocked) throw new InvalidOperationException("不支持的 DPAPI envelope 版本未被拒绝");

        bool wrongUserBlocked = false;
        tamperedEnvelope = Json.Deserialize<EncryptedAccountsFileData>(originalAccounts);
        tamperedEnvelope.userSid = "S-1-5-18";
        AtomicWriteText(AccountsFile(), Json.Serialize(tamperedEnvelope));
        wrongUserBlocked = ExpectInvalidOperation(() => LoadEncryptedAccounts(AccountsFile()));
        AtomicWriteText(AccountsFile(), originalAccounts);
        if (!wrongUserBlocked) throw new InvalidOperationException("错误 Windows 用户绑定未被拒绝");

        bool wrongEntropyBlocked = false;
        tamperedEnvelope = Json.Deserialize<EncryptedAccountsFileData>(originalAccounts);
        tamperedEnvelope.accounts[0].url = "https://tampered.example/";
        AtomicWriteText(AccountsFile(), Json.Serialize(tamperedEnvelope));
        wrongEntropyBlocked = ExpectInvalidOperation(() => LoadEncryptedAccounts(AccountsFile()));
        AtomicWriteText(AccountsFile(), originalAccounts);
        if (!wrongEntropyBlocked) throw new InvalidOperationException("DPAPI entropy / account metadata mismatch 未被拒绝");

        bool corruptCipherBlocked = false;
        tamperedEnvelope = Json.Deserialize<EncryptedAccountsFileData>(originalAccounts);
        tamperedEnvelope.accounts[0].secretProtected = "not-valid-base64!!!";
        AtomicWriteText(AccountsFile(), Json.Serialize(tamperedEnvelope));
        corruptCipherBlocked = ExpectInvalidOperation(() => LoadEncryptedAccounts(AccountsFile()));
        if (!corruptCipherBlocked) throw new InvalidOperationException("损坏的 DPAPI ciphertext 未被拒绝");
        bool corruptStoreNoFallback = ExpectInvalidOperation(
            () => FindAccount(service, "fake", "", "Broker Test Software")
        );
        AtomicWriteText(AccountsFile(), originalAccounts);
        if (!corruptStoreNoFallback)
            throw new InvalidOperationException("DPAPI 密文损坏时发生明文迁移源回退");

        bool existingStoreOverwriteBlocked = ExpectInvalidOperation(() => MigrateLegacyAccounts(false, false));
        if (!existingStoreOverwriteBlocked) throw new InvalidOperationException("迁移命令未阻止静默覆盖现有 DPAPI 存储");
        MigrationResult migration = MigrateLegacyAccounts(true, false);
        string firstBackupPath = Path.Combine(Path.GetDirectoryName(AccountsFile()), migration.backupFile ?? "");
        if (!migration.backupCreated || string.IsNullOrEmpty(migration.backupFile)
            || !File.Exists(firstBackupPath)
            || !AccountsEqual(fakeAccounts, LoadEncryptedAccounts(firstBackupPath))
            || !File.Exists(LegacyAccountsFile())
            || !AccountsEqual(fakeAccounts, LoadEncryptedAccounts(AccountsFile())))
            throw new InvalidOperationException("DPAPI 迁移、密文备份或无损验证失败");
        MigrationResult retiredMigration = MigrateLegacyAccounts(true, true);
        if (!retiredMigration.backupCreated || !retiredMigration.plaintextRetired
            || File.Exists(LegacyAccountsFile()) || !AccountsEqual(fakeAccounts, LoadEncryptedAccounts(AccountsFile())))
            throw new InvalidOperationException("验证前未保留明文源，或验证后明文退役失败");

        File.WriteAllText(LegacyAccountsFile(), originalLegacyAccounts, new UTF8Encoding(false));
        EnsurePrivateFileAcl(LegacyAccountsFile());
        File.Delete(AccountsFile());
        bool plaintextFallbackBlocked = ExpectInvalidOperation(
            () => FindAccount(service, "fake", "", "Broker Test Software")
        );
        if (!plaintextFallbackBlocked || !File.Exists(LegacyAccountsFile()))
            throw new InvalidOperationException("缺少 DPAPI 存储时发生明文回退");
        AtomicWriteText(AccountsFile(), originalAccounts);
        EnsurePrivateFileAcl(AccountsFile());
        bool websiteHostRequirementBlocked = false;
        try
        {
            AccountsFileData accountsData = LoadEncryptedAccounts(AccountsFile());
            accountsData.accounts[0].url = "https://portal.example/";
            PolicyFileData policyData = Json.Deserialize<PolicyFileData>(originalPolicy);
            policyData.allow[0].url = "https://portal.example/";
            policyData.allow[0].requireHost = false;
            policyData.allow[0].hostSuffixes = new[] { "portal.example" };
            WriteEncryptedAccountsFile(AccountsFile(), accountsData);
            AtomicWriteText(PolicyFile(), Json.Serialize(policyData));
            try
            {
                CreateRequest(service, "fake", "website-test", "Broker Test Window", "https://portal.example/", "Broker Test Software");
            }
            catch (InvalidOperationException) { websiteHostRequirementBlocked = true; }
        }
        finally
        {
            AtomicWriteText(AccountsFile(), originalAccounts);
            EnsurePrivateFileAcl(AccountsFile());
            AtomicWriteText(PolicyFile(), originalPolicy);
        }
        if (!websiteHostRequirementBlocked)
            throw new InvalidOperationException("网站账号在 requireHost=false 时未被拒绝");

        bool hardLinkBlocked = false;
        if (!CreateHardLink(hardLinkAlias, AccountsFile(), IntPtr.Zero))
            throw new InvalidOperationException("无法创建硬链接自测样本");
        try
        {
            try { EnsureNoReparsePath(AccountsFile(), sandboxRoot); }
            catch (InvalidOperationException) { hardLinkBlocked = true; }
        }
        finally
        {
            if (File.Exists(hardLinkAlias)) File.Delete(hardLinkAlias);
        }
        if (!hardLinkBlocked) throw new InvalidOperationException("账号文件硬链接别名未被拒绝");
        EnsureNoReparsePath(AccountsFile(), sandboxRoot);

        bool missingBlocked = false;
        try { CreateRequest(service, "missing", "missing-test", "Broker Test Window", "", "Broker Test Software"); }
        catch (InvalidOperationException) { missingBlocked = true; }
        if (!missingBlocked) throw new InvalidOperationException("缺少账号时未拒绝");

        string wrongId = CreateRequest(service, "fake", "negative-test", "Broker Test Window", "", "Broker Test Software");
        bool wrongWindowBlocked = false;
        using (Form wrong = NewForm("Wrong Window"))
        {
            try { FillRequestAtWindow(wrongId, wrong.Handle, null); }
            catch (InvalidOperationException) { wrongWindowBlocked = true; }
        }
        if (!wrongWindowBlocked) throw new InvalidOperationException("错误窗口未被拒绝");
        VerifyPrivateAcl(new DirectoryInfo(StateRoot()).GetAccessControl(AccessControlSections.Access));
        VerifyPrivateAcl(new DirectoryInfo(Path.Combine(StateRoot(), "requests")).GetAccessControl(AccessControlSections.Access));
        VerifyPrivateAcl(new FileInfo(Path.Combine(StateRoot(), "broker.key")).GetAccessControl(AccessControlSections.Access));
        VerifyPrivateAcl(new FileInfo(Path.Combine(StateRoot(), "audit.jsonl")).GetAccessControl(AccessControlSections.Access));

        string softwareOnlyId = CreateRequest("", "", "software-only-test", "Broker Test Window", "", "Broker Test Software");
        if (string.IsNullOrWhiteSpace(softwareOnlyId))
            throw new InvalidOperationException("仅按软件名称选择账号的请求未能创建");
        string id = CreateRequest(service, "fake", "positive-test", "Broker Test Window", "", "Broker Test Software");
        bool skipInteractiveUi = string.Equals(Environment.GetEnvironmentVariable("ARBORRELAY_SKIP_INTERACTIVE_UI_TEST"), "1", StringComparison.Ordinal);
        bool interactiveUiTest = false;
        bool filled = false;
        bool reuseBlocked = false;
        bool foregroundGuardBlocked = false;
        using (BrokerTestForm form = new BrokerTestForm())
        {
            if (Environment.UserInteractive && !skipInteractiveUi)
            {
                form.Show();
                Application.DoEvents();
                SetForegroundWindow(form.Handle);
                Application.DoEvents();
                interactiveUiTest = GetForegroundWindow() == form.Handle;
            }

            if (interactiveUiTest)
            {
                AutomationElement focused = AutomationElement.FromHandle(form.user.Handle);
                try { FillRequestAtWindow(id, form.Handle, focused); }
                catch (InvalidOperationException error)
                {
                    if (!error.Message.Contains("前台窗口已变化")) throw;
                    interactiveUiTest = false;
                }
            }

            if (interactiveUiTest)
            {
                Application.DoEvents();
                if (form.user.Text != "broker-user" || form.password.Text != fakeSecret)
                    throw new InvalidOperationException("自测字段内容不匹配：用户名长度=" + form.user.Text.Length
                        + "，密码长度=" + form.password.Text.Length + "，预期密码长度=" + fakeSecret.Length);
                filled = true;
                try { FillRequestAtWindow(id, form.Handle, AutomationElement.FromHandle(form.user.Handle)); }
                catch (InvalidOperationException) { reuseBlocked = true; }
                if (!reuseBlocked) throw new InvalidOperationException("重复使用请求编号未被拒绝");
                form.Close();
            }
            else
            {
                if (form.Visible) form.Hide();
                try { FillRequestAtWindow(id, IntPtr.Zero, null); }
                catch (InvalidOperationException error)
                {
                    foregroundGuardBlocked = error.Message.Contains("没有前台窗口")
                        || error.Message.Contains("前台窗口已变化")
                        || error.Message.Contains("当前前台窗口不是允许的登录目标");
                }
                if (!foregroundGuardBlocked) throw new InvalidOperationException("无法确认非前台窗口保护");
                if (!string.IsNullOrEmpty(form.user.Text) || !string.IsNullOrEmpty(form.password.Text))
                    throw new InvalidOperationException("无可用前台桌面时意外输入了测试凭据");
                RequestPlan remaining = Json.Deserialize<RequestPlan>(
                    ReadSafeText(Path.Combine(StateRoot(), "requests", id + ".json"))
                );
                if (remaining.used) throw new InvalidOperationException("前台检查失败后一次性请求不应被消费");
            }
        }
        string auditPath = Path.Combine(StateRoot(), "audit.jsonl");
        string auditText = File.Exists(auditPath) ? ReadSafeText(auditPath) : "";
        if (auditText.Contains(fakeSecret) || ReadSafeText(AccountsFile()).Contains(fakeSecret))
            throw new InvalidOperationException("凭据秘密意外出现在密文存储或审计日志中");
        SecureRetirePlaintextFile(LegacyAccountsFile());
        if (File.Exists(LegacyAccountsFile()))
            throw new InvalidOperationException("自测未能清理虚假明文迁移源");
        WriteResult(new {
            ok = true,
            selfTest = true,
            sandboxIsolation = true,
            privateAcl = true,
            dpapiCurrentUser = true,
            dpapiRoundTrip = true,
            dpapiUnavailableProtectBlocked = dpapiUnavailableProtectBlocked,
            dpapiUnavailableUnprotectBlocked = dpapiUnavailableUnprotectBlocked,
            dpapiUnavailableNoFallback = dpapiUnavailableNoFallback,
            dpapiWrongVersionBlocked = wrongVersionBlocked,
            dpapiWrongUserBlocked = wrongUserBlocked,
            dpapiEntropyMismatchBlocked = wrongEntropyBlocked,
            dpapiCorruptCipherBlocked = corruptCipherBlocked,
            corruptStoreNoFallback = corruptStoreNoFallback,
            plaintextFallbackBlocked = plaintextFallbackBlocked,
            migrationVerified = migration.backupCreated && retiredMigration.backupCreated,
            plaintextRetiredAfterVerification = retiredMigration.plaintextRetired,
            plaintextNotInEncryptedStoreOrAudit = true,
            reparseAndHardLinkGuard = hardLinkBlocked,
            httpsAndHostPolicy = httpBlocked && userInfoBlocked && hostPolicyMismatchBlocked && websiteHostRequirementBlocked && siblingHostBlocked && mismatchedPortBlocked,
            auditPurposeSecretGuard = purposeSecretBlocked && jsonPurposeSecretBlocked,
            explicitTestWindow = true,
            missingBlocked = true,
            wrongWindowBlocked = true,
            uiAutomation = interactiveUiTest ? "passed" : (skipInteractiveUi ? "skipped_by_ci_policy" : "skipped_no_foreground_desktop"),
            foregroundGuardBlocked = foregroundGuardBlocked,
            reuseBlocked = reuseBlocked,
            filled = filled,
            submitted = false,
            secretReturnedToAgent = false
        });
        return 0;
    }

    private static Form NewForm(string title)
    {
        return new Form { Text = title, Width = 420, Height = 180, StartPosition = FormStartPosition.CenterScreen };
    }

    private sealed class BrokerTestForm : Form
    {
        internal readonly TextBox user = new TextBox();
        internal readonly TextBox password = new TextBox();
        internal BrokerTestForm()
        {
            Text = "Broker Test Window"; Width = 420; Height = 200; StartPosition = FormStartPosition.CenterScreen; TopMost = true;
            user.SetBounds(80, 30, 260, 30); user.TabIndex = 0; user.TabStop = true;
            password.SetBounds(80, 75, 260, 30); password.TabIndex = 1; password.TabStop = true; password.UseSystemPasswordChar = true;
            Controls.Add(user); Controls.Add(password);
        }
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct NativeFileTime
    {
        public uint Low;
        public uint High;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct ByHandleFileInformation
    {
        public uint FileAttributes;
        public NativeFileTime CreationTime;
        public NativeFileTime LastAccessTime;
        public NativeFileTime LastWriteTime;
        public uint VolumeSerialNumber;
        public uint FileSizeHigh;
        public uint FileSizeLow;
        public uint NumberOfLinks;
        public uint FileIndexHigh;
        public uint FileIndexLow;
    }

    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern SafeFileHandle CreateFile(string fileName, uint desiredAccess, uint shareMode,
        IntPtr securityAttributes, uint creationDisposition, uint flagsAndAttributes, IntPtr templateFile);
    [DllImport("kernel32.dll", SetLastError = true)]
    private static extern bool GetFileInformationByHandle(SafeFileHandle handle, out ByHandleFileInformation information);
    [DllImport("kernel32.dll", CharSet = CharSet.Unicode, SetLastError = true)]
    private static extern bool CreateHardLink(string newFileName, string existingFileName, IntPtr securityAttributes);
    [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint processId);
    [DllImport("user32.dll")] private static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll", CharSet = CharSet.Unicode)] private static extern int GetWindowText(IntPtr hWnd, StringBuilder text, int count);
    [DllImport("user32.dll")] private static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] private static extern IntPtr SetActiveWindow(IntPtr hWnd);
    [DllImport("user32.dll")] private static extern IntPtr SetFocus(IntPtr hWnd);
    [DllImport("user32.dll", SetLastError = true)] private static extern uint SendInput(uint nInputs, INPUT[] pInputs, int cbSize);
    [DllImport("user32.dll")] private static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);
}

internal sealed class EncryptedAccountsFileData
{
    public int version { get; set; }
    public string protection { get; set; }
    public string userSid { get; set; }
    public string createdAt { get; set; }
    public List<EncryptedAccountEntry> accounts { get; set; }
}
internal sealed class EncryptedAccountEntry
{
    public string id { get; set; }
    public string service { get; set; }
    public string url { get; set; }
    public string software { get; set; }
    public string secretType { get; set; }
    public string usernameProtected { get; set; }
    public string secretProtected { get; set; }
    public string notesProtected { get; set; }
}
internal sealed class MigrationResult
{
    public int accountCount { get; set; }
    public bool backupCreated { get; set; }
    public string backupFile { get; set; }
    public bool plaintextRetired { get; set; }
}
internal sealed class AccountsFileData { public List<AccountEntry> accounts { get; set; } }
internal sealed class AccountEntry
{
    public string id { get; set; }
    public string service { get; set; }
    public string url { get; set; }
    public string software { get; set; }
    public string username { get; set; }
    public string secretType { get; set; }
    public string secret { get; set; }
    public string notes { get; set; }
}
internal sealed class PolicyFileData { public List<PolicyEntry> allow { get; set; } }
internal sealed class PolicyEntry
{
    public string service { get; set; }
    public string url { get; set; }
    public string software { get; set; }
    public string[] windowTitlePatterns { get; set; }
    public string[] hostSuffixes { get; set; }
    public bool requireHost { get; set; }
}
internal sealed class RequestPlan
{
    public string requestId { get; set; }
    public string service { get; set; }
    public string accountId { get; set; }
    public string purpose { get; set; }
    public string targetTitle { get; set; }
    public string url { get; set; }
    public string software { get; set; }
    public string expiresUtc { get; set; }
    public bool used { get; set; }
    public string signature { get; set; }
}
