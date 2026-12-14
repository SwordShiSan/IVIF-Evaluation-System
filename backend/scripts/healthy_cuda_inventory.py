from evaluation.gpu_inventory import cuda_device_inventory


for item in cuda_device_inventory()["healthy"]:
    index = int(item["device"].partition(":")[2])
    print(index, item["gpu_uuid"])
