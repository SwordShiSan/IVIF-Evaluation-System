## Approach

Bind each expanded SAM file to an existing catalog sample and to the byte identity of the corresponding modality. Check the selected file when preparing the isolated input view. Within the container, decode the verified bytes and use forward pre-hooks on the checkpoint's SAM modules to verify that both resulting tensors are passed through. Include digests and stage indices in the sample output metadata.
