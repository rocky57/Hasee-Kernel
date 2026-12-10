// SPDX-License-Identifier: GPL-2.0-only
/* Quanta QTH6 / Hasee SU272: firmware-mediated fan tachometer.
 * FSSP writes SFAN=0 or 2; semantics are not documented. Do not write it.
 * Linux ACPI thermal already requests the standard active cooling policy.
 */
#include <linux/acpi.h>
#include <linux/dmi.h>
#include <linux/err.h>
#include <linux/hwmon.h>
#include <linux/module.h>
#include <linux/mutex.h>
#include <linux/platform_device.h>
#include <linux/string.h>

#define FRSP "\\_TZ.TZ01.FRSP"
#define ECOK "\\ECOK"
#define EXPECTED_DSDT_LEN 63427
#define EXPECTED_DSDT_CHECKSUM 0x5e
static struct platform_device *pdev;
static DEFINE_MUTEX(fan_lock);
static const struct dmi_system_id qth6[] = {
    { .ident = "Hasee QTH6 SU272", .matches = {
        DMI_EXACT_MATCH(DMI_SYS_VENDOR, "Hasee"),
        DMI_EXACT_MATCH(DMI_PRODUCT_NAME, "QTH6"),
        DMI_EXACT_MATCH(DMI_PRODUCT_VERSION, "03"),
        DMI_EXACT_MATCH(DMI_BIOS_VERSION, "SU272"),
    } }, { }
};
/* No MODULE_DEVICE_TABLE: do not autoload on an unchecked firmware. */
static bool firmware_matches(void)
{
    struct acpi_table_header *hdr;
    bool ok;
    if (ACPI_FAILURE(acpi_get_table(ACPI_SIG_DSDT, 1, &hdr)))
        return false;
    ok = hdr->length == EXPECTED_DSDT_LEN &&
         hdr->checksum == EXPECTED_DSDT_CHECKSUM &&
         hdr->revision == 1 && !memcmp(hdr->oem_id, "QUANTA", 6) &&
         !memcmp(hdr->oem_table_id, "QUANTA\0\0", 8);
    acpi_put_table(hdr);
    return ok;
}
static int read_rpm(unsigned long long *rpm)
{
    unsigned long long ready;
    acpi_status status;
    int ret = 0;
    mutex_lock(&fan_lock);
    status = acpi_evaluate_integer(NULL, ECOK, NULL, &ready);
    if (ACPI_FAILURE(status) || ready != 1) {
        ret = -EAGAIN;
        goto done;
    }
    status = acpi_evaluate_integer(NULL, FRSP, NULL, rpm);
    if (ACPI_FAILURE(status))
        ret = -EIO;
    /* The AML claims FMAX=5000. Allow some tolerance, reject implausible data. */
    else if (*rpm > 10000)
        ret = -ERANGE;
done:
    mutex_unlock(&fan_lock);
    return ret;
}
static ssize_t fan1_input_show(struct device *dev, struct device_attribute *attr, char *buf)
{
    unsigned long long rpm;
    int ret = read_rpm(&rpm);
    return ret ? ret : sysfs_emit(buf, "%llu\n", rpm);
}
static DEVICE_ATTR_RO(fan1_input);
static ssize_t fan1_label_show(struct device *dev, struct device_attribute *attr, char *buf)
{
    return sysfs_emit(buf, "QTH6 EC tachometer\n");
}
static DEVICE_ATTR_RO(fan1_label);
static struct attribute *hasee_attrs[] = { &dev_attr_fan1_input.attr, &dev_attr_fan1_label.attr, NULL };
ATTRIBUTE_GROUPS(hasee);
static int __init hasee_fan_init(void)
{
    struct device *hwmon;
    acpi_handle method;
    if (acpi_disabled || !dmi_check_system(qth6) || !firmware_matches() ||
        ACPI_FAILURE(acpi_get_handle(NULL, FRSP, &method)))
        return -ENODEV;
    pdev = platform_device_register_simple("hasee-fan", -1, NULL, 0);
    if (IS_ERR(pdev))
        return PTR_ERR(pdev);
    hwmon = devm_hwmon_device_register_with_groups(&pdev->dev, "hasee_fan", NULL, hasee_groups);
    if (IS_ERR(hwmon)) {
        platform_device_unregister(pdev);
        return PTR_ERR(hwmon);
    }
    pr_info("hasee_fan: firmware RPM telemetry enabled; EC fan policy unchanged\n");
    return 0;
}
static void __exit hasee_fan_exit(void) { platform_device_unregister(pdev); }
module_init(hasee_fan_init);
module_exit(hasee_fan_exit);
MODULE_LICENSE("GPL");
MODULE_DESCRIPTION("Hasee QTH6 SU272 firmware fan tachometer");
MODULE_VERSION("1.8");
