# -*- coding: utf-8 -*-
import sys
import os

import cv2

sys.path.append(os.getcwd())
os.environ['KMP_DUPLICATE_LIB_OK'] = 'True'
os.environ['CUDA_VISIBLE_DEVICES'] = '0'
import torch
from tqdm import tqdm
import logging
logging.basicConfig(level=logging.CRITICAL)
import numpy as np

from utils import image_read_cv2,img_save
from nets.Ufuser import Ufuser


def RGB2YCbCr(rgb_image):
    """
    Tensor:BC(3)HW->BC(1)HW
    将RGB格式转换为YCrCb格式
    用于中间结果的色彩空间转换中,因为此时rgb_image默认size是[B, C, H, W]
    :param rgb_image: RGB格式的图像数据
    :return: Y, Cr, Cb
    """

    R = rgb_image[:, 0:1]
    G = rgb_image[:, 1:2]
    B = rgb_image[:, 2:3]
    Y = 0.299 * R + 0.587 * G + 0.114 * B
    Cr = (R - Y) * 0.713 + 0.5
    Cb = (B - Y) * 0.564 + 0.5

    Y = Y.clamp(0.0, 1.0)
    Cr = Cr.clamp(0.0, 1.0).detach()
    Cb = Cb.clamp(0.0, 1.0).detach()
    return Y, Cb, Cr


def YCbCr2RGB(Y, Cb, Cr):
    """
    Tensor:BC(1)HW->BCHW
    将YcrCb格式转换为RGB格式
    :param Y:
    :param Cb:
    :param Cr:
    :return:
    """
    ycrcb = torch.cat([Y, Cr, Cb], dim=1)
    B, C, W, H = ycrcb.shape
    im_flat = ycrcb.transpose(1, 3).transpose(1, 2).reshape(-1, 3)
    mat = torch.tensor([[1.0, 1.0, 1.0], [1.403, -0.714, 0.0], [0.0, -0.344, 1.773]]
                       ).to(Y.device)
    bias = torch.tensor([0.0 / 255, -0.5, -0.5]).to(Y.device)
    temp = (im_flat + bias).mm(mat)
    out = temp.reshape(B, W, H, C).transpose(1, 3).transpose(2, 3)
    out = out.clamp(0, 1.0)
    return out

# path_ir=r"test_img\ir"
# path_vi=r"test_img\vi"
# path_save=r"test_result"

# path_ir=r"/mnt/nas/lailihao/MSRS/train/inf/"
# path_vi=r"/mnt/nas/lailihao/MSRS/train/vis/"
# path_save=r"/mnt/nas/niejiangtao/MRFS-main/Com_method/MSRSFusion/JPEGImages_EMMA"
# path_model=r"model/EMMA_MSRS01-09-16-16.pth"

# path_ir=r"/mnt/nas/lailihao/FMB/train/Infrared/"
# path_vi=r"/mnt/nas/lailihao/FMB/train/Visible/"
# path_save=r"/mnt/nas/niejiangtao/MRFS-main/Com_method/FMBFusion/JPEGImages_EMMA"
# path_model=r"model/EMMA_FMB01-09-16-18.pth"

path_ir=r"/nas/lailihao103/datasets/M3FD/train/inf"
path_vi=r"/nas/lailihao103/datasets/M3FD/train/vis"
path_save=r"/nas/lailihao103/projects/FusionCompare/CompareData/M3FDFusion/EMMA/images"
path_model=r"model/EMMA.pth"

device = 'cuda' if torch.cuda.is_available() else 'cpu'
model=Ufuser().to(device)
model.load_state_dict(torch.load(path_model))
model.eval()

with torch.no_grad():
    for imgname in tqdm(os.listdir(path_ir)):

        IR = image_read_cv2(os.path.join(path_ir, imgname), 'GRAY')[np.newaxis,np.newaxis,...]/255
        # VI = image_read_cv2(os.path.join(path_vi, imgname), 'RGB')[np.newaxis,np.newaxis,...]/255
        VI = image_read_cv2(os.path.join(path_vi, imgname), 'RGB')[np.newaxis,...]/255
        VI = VI.transpose(0, 3, 1, 2)

        # VI = ((torch.FloatTensor(VI))).to(device)
        # IR = ((torch.FloatTensor(IR))).to(device)
        VI,VI_CB,VI_CR = RGB2YCbCr((torch.FloatTensor(VI)))
        VI_CB=VI_CB.to(device)
        VI_CR=VI_CR.to(device)

        h, w = IR.shape[2:]
        h1 = h - h % 32
        w1 = w - w % 32
        h2 = h % 32
        w2 = w % 32

        if h1==h and w1==w: # Image size can be divided by 32
            ir = ((torch.FloatTensor(IR))).to(device)
            vi = ((torch.FloatTensor(VI))).to(device)
            data_Fuse=model(ir,vi)
            data_Fuse=(data_Fuse-torch.min(data_Fuse))/(torch.max(data_Fuse)-torch.min(data_Fuse))
            data_Fuse = YCbCr2RGB(data_Fuse, VI_CB, VI_CR)
            data_Fuse = data_Fuse.permute(0,2,3,1)
            fused_image = np.squeeze((data_Fuse * 255).cpu().numpy()).astype(np.uint8)
            # fused_image=cv2.cvtColor(fused_image,cv2.COLOR_RGB2BGR)

            img_save(fused_image, imgname.split(sep='.')[0], path_save)
        else:
            # Upper left
            fused_temp=np.zeros((h,w),dtype=np.float32)
            ir_temp = ((torch.FloatTensor(IR))[:,:,:h1,:w1]).to(device)
            vi_temp = ((torch.FloatTensor(VI))[:,:,:h1,:w1]).to(device)
            data_Fuse=model(ir_temp,vi_temp)
            fused_image = np.squeeze((data_Fuse * 255).cpu().numpy())
            fused_temp[:h1,:w1]=fused_image

            # upper right
            if w1!=w:
                ir_temp = ((torch.FloatTensor(IR))[:,:,:h1,-w1:]).to(device)
                vi_temp = ((torch.FloatTensor(VI))[:,:,:h1,-w1:]).to(device)
                data_Fuse=model(ir_temp,vi_temp)
                fused_image = np.squeeze((data_Fuse * 255).cpu().numpy())
                fused_temp[:h1,-w2:]=fused_image[:,-w2:]

            # lower left
            if h1!=h:
                ir_temp = ((torch.FloatTensor(IR))[:,:,-h1:,:w1]).to(device)
                vi_temp = ((torch.FloatTensor(VI))[:,:,-h1:,:w1]).to(device)
                data_Fuse=model(ir_temp,vi_temp)
                fused_image = np.squeeze((data_Fuse * 255).cpu().numpy())
                fused_temp[-h2:,:w1]=fused_image[-h2:,:]


            # lower right
            if h1!=h and w1!=w:
                ir_temp = ((torch.FloatTensor(IR))[:,:,-h1:,-w1:]).to(device)
                vi_temp = ((torch.FloatTensor(VI))[:,:,-h1:,-w1:]).to(device)
                data_Fuse=model(ir_temp,vi_temp)
                fused_image = np.squeeze((data_Fuse * 255).cpu().numpy())
                fused_temp[-h2:,-w2:]=fused_image[-h2:,-w2:]

            fused_temp=(fused_temp-np.min(fused_temp))/(np.max(fused_temp)-np.min(fused_temp))
            fused_temp = YCbCr2RGB(torch.FloatTensor(fused_temp).unsqueeze(0).unsqueeze(0).to(device), VI_CB, VI_CR).permute(0, 2, 3, 1)
            fused_temp=np.squeeze((fused_temp.cpu().numpy())*255).astype(np.uint8)
            img_save(fused_temp, imgname.split(sep='.')[0], path_save)
