# Automated Linux User Onboarding & Provisioning System

**A Python and Bash-based solution for automating Linux user lifecycle management, storage allocation, and access control.**

## Overview

This project implements an automated user onboarding and provisioning system for Linux environments.

It aims to simplify system administration by automating the creation, configuration, modification, and deletion of employee accounts.

Instead of manually executing multiple Linux commands for each new employee, administrators can provide a CSV or JSON file containing user information, and the system automatically handles the provisioning process.

The solution combines Python automation with Bash scripting and Linux administration tools to ensure efficient, consistent, and secure user management.

## Key Features

- **Automated User Provisioning:** Create multiple Linux accounts from CSV and JSON files.
- **User Lifecycle Management:** Add, modify, list, and safely delete user accounts.
- **Automatic Password Generation:** Generate secure temporary passwords and force password changes at first login.
- **Group and Role Management:** Organize users by department and assign role-based permissions.
- **SSH Authentication:** Configure public key authentication for secure remote access.
- **LVM Storage Management:** Create and manage logical volumes for user home directories.
- **Disk Quotas:** Apply individual and group storage limits using soft and hard quotas.
- **Access Control Lists (ACL):** Configure advanced permissions for departmental shared directories.
- **Role-Based Sudo Privileges:** Assign restricted administrative permissions according to user roles.
- **Logging and Validation:** Track administrative operations and validate user information before provisioning.
- **Dry-Run Mode:** Preview operations before applying system changes.

## Technologies Used

| Technology | Purpose |
|---|---|
| Python 3 | Main automation and user management |
| Bash | Linux system configuration |
| Linux / Ubuntu | Operating environment |
| LVM | Flexible storage management |
| CSV / JSON | User data input |
| SSH | Secure remote authentication |
| ACL | Advanced file permissions |
| Sudoers | Role-based administrative privileges |
| Disk Quotas | User and group storage limitations |

## Project Architecture

```text
                    CSV / JSON Files
                           |
                           v
                    onboard.py
                   (Python CLI)
                           |
          +----------------+----------------+
          |                |                |
          v                v                v
      User Accounts    Groups & Roles    SSH Keys
          |                |                |
          +----------------+----------------+
                           |
                           v
                  Linux Configuration
                           |
          +----------------+----------------+
          |                |                |
          v                v                v
        LVM             Disk Quotas        ACL
          |
          v
       /home
                           |
                           v
                    Sudo Privileges
                           |
                           v
                  Logging & Validation
```

## Project Structure

```text
onboarding/
│
├── onboard.py
│
├── config/
│   └── config.json
│
├── data/
│   ├── users.csv
│   ├── users.json
│   ├── users_erreurs.csv
│   └── ssh_keys/
│       ├── asalhi.pub
│       ├── mtrabelsi.pub
│       └── sbenali.pub
│
├── scripts/
│   ├── setup_lvm_quota.sh
│   ├── verifier.sh
│   └── test_quota.sh
│
├── captures/
│
├── Onboarding et provisionnement d'utilisateurs automatisé.pdf
│
└── README.md
```

## User Roles

The system supports five predefined roles:

| Role | Storage Soft Limit | Storage Hard Limit | Sudo Privileges |
|---|---:|---:|---|
| Admin | 2 GB | 2500 MB | Restricted system administration |
| Developer | 1 GB | 1200 MB | Apache2 service management |
| Support | 500 MB | 600 MB | Restricted password management |
| Employee | 500 MB | 600 MB | No sudo privileges |
| Intern | 200 MB | 250 MB | No sudo privileges |

Users are also assigned to departments such as IT, HR, Finance, and Management.

All role and department settings can be customized in `config/config.json`.

## Installation and Setup

### Requirements

- Ubuntu Linux virtual machine.
- Python 3.
- Bash.
- A dedicated empty virtual disk for LVM storage.
- Root or sudo privileges.
- Required Linux packages: `lvm2`, `quota`, `acl`, and `rsync`.

### 1. Clone the repository

```bash
git clone https://github.com/nadaAchour12/Syst-me-d-Onboarding-et-de-Provisionnement-d-Utilisateurs-Automatis-.git

cd Syst-me-d-Onboarding-et-de-Provisionnement-d-Utilisateurs-Automatis-
```

### 2. Make scripts executable

```bash
chmod +x onboard.py
chmod +x scripts/*.sh
```

### 3. Configure LVM and disk quotas

First, identify the dedicated empty disk:

```bash
lsblk
```

Then execute the setup script:

```bash
sudo scripts/setup_lvm_quota.sh /dev/sdb 8G
```

**Important:** Replace `/dev/sdb` with the correct dedicated empty disk. This operation formats the selected disk and destroys its existing data. Never use your system disk.

### 4. Initialize the environment

Preview the operations:

```bash
sudo python3 onboard.py --dry-run init
```

Initialize the environment:

```bash
sudo python3 onboard.py init
```

This creates the departmental groups, role groups, shared directories, ACL configurations, and sudoers policies.

## Usage

### Bulk User Creation

Create accounts from a CSV file:

```bash
sudo python3 onboard.py create -f data/users.csv
```

Or from a JSON file:

```bash
sudo python3 onboard.py create -f data/users.json
```

### Add a Single User

```bash
sudo python3 onboard.py add \
  --prenom Nada \
  --nom Achour \
  --departement informatique \
  --role developpeur
```

### List Managed Users

```bash
sudo python3 onboard.py list
```

### Modify a User

Change a user's role:

```bash
sudo python3 onboard.py modify nhamdi --role developpeur
```

Change a department:

```bash
sudo python3 onboard.py modify igharbi --departement rh
```

Reset a password:

```bash
sudo python3 onboard.py modify igharbi --reset-password
```

### Delete a User

```bash
sudo python3 onboard.py delete username
```

The deletion process includes account protection, process termination, home directory archiving, and account removal.

### Dry-Run Mode

Preview commands without making actual system changes:

```bash
sudo python3 onboard.py --dry-run create -f data/users.csv
```

## Testing and Verification

The project includes dedicated scripts to verify its functionality.

### System Verification

```bash
sudo scripts/verifier.sh asalhi
```

Checks account information, groups, SSH configuration, permissions, quotas, LVM, ACL, and sudoers settings.

### Disk Quota Testing

```bash
sudo scripts/test_quota.sh nhamdi
```

Attempts to write data beyond the configured storage limit to demonstrate quota enforcement.

### Manual Quota Inspection

```bash
sudo quota -us nhamdi
sudo repquota -gs /home
```

### SSH Authentication

The system supports SSH public key authentication through authorized keys.

Example:

```bash
ssh username@server_ip
```

### Sudo Privilege Verification

```bash
sudo -l -U asalhi
sudo -l -U mtrabelsi
```

These commands display the privileges assigned to each user.

## Security Considerations

Security is an important part of this project.

- Temporary passwords are generated using Python's `secrets` module.
- Users must change their temporary passwords at first login.
- Password credential files are restricted to root (`chmod 600`).
- Home directories are protected using restrictive permissions.
- SSH private keys are never stored on the server.
- Sudo privileges follow the principle of least privilege.
- Sudoers configurations are validated before installation.
- User information is validated before account creation.
- Managed accounts are protected against accidental deletion.
- Administrative operations are recorded in system logs.

## Future Improvements

Potential enhancements include:

- Web-based administration dashboard.
- Email notification for new user credentials.
- LDAP / Active Directory integration.
- Centralized logging and monitoring.
- Automated employee onboarding through an HR system.

## Documentation

The repository also includes a project presentation/report in PDF format, containing the project details and implementation screenshots.

## Author

**Nada Achour**

Software Engineering Student

GitHub: [@nadaAchour12](https://github.com/nadaAchour12)

---

*Automating Linux administration through Python, Bash, and secure system management.*
